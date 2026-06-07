// OpenRouter chat-completions client (stdlib net/http). Mirrors llm_client.py:
// env/.env config, 429/5xx backoff, choices validation.
package agent

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

var retryCodes = map[int]bool{429: true, 500: true, 502: true, 503: true, 529: true}

type LLMClient struct {
	apiKey  string
	baseURL string
	Model   string
}

func loadDotenv() map[string]string {
	out := map[string]string{}
	// impl/go/internal/agent -> impl/go/.env
	exe, _ := os.Executable()
	candidates := []string{
		filepath.Join(filepath.Dir(exe), ".env"),
		".env",
	}
	for _, p := range candidates {
		f, err := os.Open(p)
		if err != nil {
			continue
		}
		sc := bufio.NewScanner(f)
		for sc.Scan() {
			line := strings.TrimSpace(sc.Text())
			if line == "" || strings.HasPrefix(line, "#") {
				continue
			}
			if eq := strings.IndexByte(line, '='); eq != -1 {
				out[strings.TrimSpace(line[:eq])] = strings.TrimSpace(line[eq+1:])
			}
		}
		f.Close()
		break
	}
	return out
}

func NewLLMClient() *LLMClient {
	dot := loadDotenv()
	pick := func(name, fallback string) string {
		if v := os.Getenv(name); v != "" {
			return v
		}
		if v, ok := dot[name]; ok && v != "" {
			return v
		}
		return fallback
	}
	return &LLMClient{
		apiKey:  pick("OPENROUTER_API_KEY", ""),
		baseURL: strings.TrimRight(pick("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"), "/"),
		Model:   pick("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
	}
}

func (c *LLMClient) IsConfigured() bool {
	return c.apiKey != "" && c.apiKey != "REPLACE_WITH_YOUR_OPENROUTER_KEY"
}

type chatMessage struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

func (c *LLMClient) Chat(messages []chatMessage, maxTokens int, temperature float64) (string, error) {
	if !c.IsConfigured() {
		return "", errors.New("no OPENROUTER_API_KEY configured (set it in impl/go/.env)")
	}
	body, _ := json.Marshal(map[string]any{
		"model": c.Model, "messages": messages, "max_tokens": maxTokens, "temperature": temperature,
	})
	client := &http.Client{Timeout: 120 * time.Second}
	maxRetries := 4
	var lastErr string
	for attempt := 0; attempt < maxRetries; attempt++ {
		req, _ := http.NewRequest("POST", c.baseURL+"/chat/completions", bytes.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+c.apiKey)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("HTTP-Referer", "https://optimaize.local/work")
		req.Header.Set("X-Title", "OptimAIze-Work")
		resp, err := client.Do(req)
		if err != nil {
			lastErr = err.Error()
			time.Sleep(backoff(attempt))
			continue
		}
		data, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		if resp.StatusCode != 200 {
			lastErr = fmt.Sprintf("HTTP %d: %s", resp.StatusCode, trim(string(data), 200))
			if retryCodes[resp.StatusCode] {
				time.Sleep(backoff(attempt))
				continue
			}
			return "", errors.New("LLM " + lastErr)
		}
		var parsed struct {
			Choices []struct {
				Message struct {
					Content string `json:"content"`
				} `json:"message"`
			} `json:"choices"`
		}
		if json.Unmarshal(data, &parsed) != nil || len(parsed.Choices) == 0 {
			return "", fmt.Errorf("LLM returned an invalid response body: %s", trim(string(data), 500))
		}
		return parsed.Choices[0].Message.Content, nil
	}
	return "", fmt.Errorf("LLM unreachable after %d attempts: %s", maxRetries, lastErr)
}

func backoff(attempt int) time.Duration {
	s := 1 << attempt * 2
	if s > 20 {
		s = 20
	}
	return time.Duration(s) * time.Second
}

func trim(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n]
}
