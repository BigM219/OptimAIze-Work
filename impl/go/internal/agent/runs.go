// In-memory run store. Mirrors the Python runs.py state machine.
package agent

import (
	"crypto/rand"
	"encoding/hex"
	"sync"
	"time"
)

type RunStep struct {
	Index       int            `json:"index"`
	Timestamp   float64        `json:"timestamp"`
	Thought     string         `json:"thought"`
	Tool        string         `json:"tool"`
	Args        map[string]any `json:"args"`
	Observation string         `json:"observation"`
}

type Run struct {
	RunID           string    `json:"run_id"`
	Prompt          string    `json:"prompt"`
	SandboxID       *string   `json:"sandbox_id"`
	State           string    `json:"state"`
	Scripted        bool      `json:"scripted"`
	CreatedAt       float64   `json:"created_at"`
	UpdatedAt       float64   `json:"updated_at"`
	Steps           []RunStep `json:"steps"`
	FinalOutputPath *string   `json:"final_output_path"`
	FinalSummary    *string   `json:"final_summary"`
	Error           *string   `json:"error"`
	CancelRequested bool      `json:"cancel_requested"`
}

type RunStore struct {
	mu   sync.Mutex
	runs map[string]*Run
}

func NewRunStore() *RunStore { return &RunStore{runs: make(map[string]*Run)} }

func now() float64 { return float64(time.Now().UnixNano()) / 1e9 }

func runID() string {
	buf := make([]byte, 6)
	_, _ = rand.Read(buf)
	return "run_" + hex.EncodeToString(buf)
}

func (s *RunStore) Create(prompt string, scripted bool) *Run {
	s.mu.Lock()
	defer s.mu.Unlock()
	r := &Run{
		RunID: runID(), Prompt: prompt, State: "pending", Scripted: scripted,
		CreatedAt: now(), UpdatedAt: now(), Steps: []RunStep{},
	}
	s.runs[r.RunID] = r
	return r
}

func (s *RunStore) Get(id string) (*Run, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	r, ok := s.runs[id]
	return r, ok
}

func (s *RunStore) List() []*Run {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]*Run, 0, len(s.runs))
	for _, r := range s.runs {
		out = append(out, r)
	}
	// newest first
	for i := 0; i < len(out); i++ {
		for j := i + 1; j < len(out); j++ {
			if out[j].CreatedAt > out[i].CreatedAt {
				out[i], out[j] = out[j], out[i]
			}
		}
	}
	return out
}

func (s *RunStore) SetState(id, state string, errMsg *string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if r, ok := s.runs[id]; ok {
		r.State = state
		if errMsg != nil {
			r.Error = errMsg
		}
		r.UpdatedAt = now()
	}
}

func (s *RunStore) SetSandbox(id, sandboxID string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if r, ok := s.runs[id]; ok {
		r.SandboxID = &sandboxID
		r.UpdatedAt = now()
	}
}

func (s *RunStore) AddStep(id, thought, tool string, args map[string]any, observation string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if r, ok := s.runs[id]; ok {
		r.Steps = append(r.Steps, RunStep{
			Index: len(r.Steps), Timestamp: now(), Thought: thought, Tool: tool, Args: args, Observation: observation,
		})
		r.UpdatedAt = now()
	}
}

func (s *RunStore) Finish(id string, summary, outputPath *string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if r, ok := s.runs[id]; ok {
		r.State = "succeeded"
		r.FinalSummary = summary
		r.FinalOutputPath = outputPath
		r.UpdatedAt = now()
	}
}

func (s *RunStore) Cancel(id string) (*Run, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	r, ok := s.runs[id]
	if !ok {
		return nil, false
	}
	r.CancelRequested = true
	if r.State == "pending" || r.State == "running" {
		r.State = "cancelled"
	}
	r.UpdatedAt = now()
	return r, true
}

func (s *RunStore) cancelRequested(id string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if r, ok := s.runs[id]; ok {
		return r.CancelRequested
	}
	return false
}
