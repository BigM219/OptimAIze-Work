// Agent tools + action parser. Mirrors the Python tools.py.
package agent

import (
	"encoding/json"
	"fmt"
	"strings"

	"optimaize-work-go/internal/sandbox"
)

const maxObservationChars = 4000

type ToolCall struct {
	Tool    string         `json:"tool"`
	Args    map[string]any `json:"args"`
	Thought string         `json:"thought"`
}

type ToolResult struct {
	Observation string
	IsFinish    bool
	OutputPath  string
	Summary     string
	ExitCode    int
	Failed      bool
}

func truncate(s string) string {
	if len(s) <= maxObservationChars {
		return s
	}
	half := maxObservationChars / 2
	return s[:half] + fmt.Sprintf("\n...[%d chars truncated]...\n", len(s)-maxObservationChars) + s[len(s)-half:]
}

func ExecuteTool(backend *sandbox.ProcessBackend, sandboxID string, call ToolCall) ToolResult {
	args := call.Args
	switch call.Tool {
	case "finish":
		return ToolResult{
			Observation: "FINISHED: " + asString(args["summary"]),
			IsFinish:    true,
			OutputPath:  asString(args["output_path"]),
			Summary:     asString(args["summary"]),
		}
	case "run_command":
		command := asString(args["command"])
		if command == "" {
			return ToolResult{Observation: "ERROR: run_command requires 'command'.", Failed: true}
		}
		timeoutS := asFloat(args["timeout_s"], 120)
		r, err := backend.Exec(sandboxID, command, "", nil, timeoutS)
		if err != nil {
			return ToolResult{Observation: "ERROR: " + err.Error(), Failed: true}
		}
		flags := ""
		if r.TimedOut {
			flags += " TIMED_OUT"
		}
		if r.KilledByCap {
			flags += " KILLED_BY_CAP"
		}
		obs := fmt.Sprintf("exit_code=%d duration=%.3fs%s\n--- stdout ---\n%s\n--- stderr ---\n%s",
			r.ExitCode, r.DurationS, flags, r.Stdout, r.Stderr)
		failed := r.ExitCode != 0 || r.TimedOut || r.KilledByCap
		return ToolResult{Observation: truncate(obs), ExitCode: r.ExitCode, Failed: failed}
	case "write_file":
		p := asString(args["path"])
		if p == "" {
			return ToolResult{Observation: "ERROR: write_file requires 'path'.", Failed: true}
		}
		entry, err := backend.WriteFile(sandboxID, p, asString(args["content"]))
		if err != nil {
			return ToolResult{Observation: "ERROR writing " + p + ": " + err.Error(), Failed: true}
		}
		return ToolResult{Observation: fmt.Sprintf("wrote %s (%d bytes)", entry.Path, entry.Size)}
	case "read_file":
		p := asString(args["path"])
		if p == "" {
			return ToolResult{Observation: "ERROR: read_file requires 'path'.", Failed: true}
		}
		content, err := backend.ReadFile(sandboxID, p)
		if err != nil {
			return ToolResult{Observation: "ERROR reading " + p + ": " + err.Error(), Failed: true}
		}
		return ToolResult{Observation: truncate("--- " + p + " ---\n" + content)}
	case "list_files":
		p := asString(args["path"])
		if p == "" {
			p = "."
		}
		entries, err := backend.List(sandboxID, p)
		if err != nil {
			return ToolResult{Observation: "ERROR listing " + p + ": " + err.Error(), Failed: true}
		}
		var sb strings.Builder
		sb.WriteString("--- " + p + " ---\n")
		for _, e := range entries {
			kind := "f"
			if e.IsDir {
				kind = "d"
			}
			sb.WriteString(fmt.Sprintf("%s %s (%dB)\n", kind, e.Path, e.Size))
		}
		return ToolResult{Observation: truncate(sb.String())}
	default:
		return ToolResult{Observation: "ERROR: unknown tool '" + call.Tool + "'.", Failed: true}
	}
}

// ParseAction extracts one JSON action: a fenced ```json block or a bare object.
func ParseAction(text string) *ToolCall {
	block := extractJSONBlock(text)
	if block == "" {
		return nil
	}
	var raw map[string]any
	if json.Unmarshal([]byte(block), &raw) != nil {
		return nil
	}
	tool, ok := raw["tool"].(string)
	if !ok {
		return nil
	}
	args, _ := raw["args"].(map[string]any)
	if args == nil {
		args = map[string]any{}
	}
	thought, _ := raw["thought"].(string)
	return &ToolCall{Tool: tool, Args: args, Thought: thought}
}

func extractJSONBlock(text string) string {
	parts := strings.Split(text, "```")
	for i := 1; i < len(parts); i += 2 {
		chunk := strings.TrimLeft(parts[i], " \t\r\n")
		if strings.HasPrefix(strings.ToLower(chunk), "json") {
			chunk = chunk[4:]
		}
		chunk = strings.TrimSpace(chunk)
		if strings.HasPrefix(chunk, "{") {
			return chunk
		}
	}
	start := strings.IndexByte(text, '{')
	end := strings.LastIndexByte(text, '}')
	if start != -1 && end != -1 && end > start {
		return text[start : end+1]
	}
	return ""
}

func asString(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return ""
}
func asFloat(v any, def float64) float64 {
	if f, ok := v.(float64); ok {
		return f
	}
	return def
}
