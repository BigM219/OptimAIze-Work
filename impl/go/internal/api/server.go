// HTTP API: reproduces the Python module's routes exactly (snake_case wire
// format, /api/v1 paths, status codes), using stdlib net/http.
package api

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"regexp"
	"strings"

	"optimaize-work-go/internal/agent"
	"optimaize-work-go/internal/policy"
	"optimaize-work-go/internal/sandbox"
	"optimaize-work-go/internal/types"
)

const (
	service = "OptimAIze Work API"
	version = "0.1.0"
)

type Server struct {
	mgr    *sandbox.Manager
	store  *agent.RunStore
	engine *agent.Engine
	webDir string
}

func NewServer(mgr *sandbox.Manager, webDir string) *Server {
	store := agent.NewRunStore()
	return &Server{mgr: mgr, store: store, engine: agent.NewEngine(store, mgr), webDir: webDir}
}

func (s *Server) Manager() *sandbox.Manager { return s.mgr }

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, err error) {
	status := 500
	if we, ok := err.(*types.WorkError); ok {
		status = we.Status
	}
	writeJSON(w, status, map[string]string{"detail": err.Error()})
}

func requireAPIKey(r *http.Request) error {
	expected := strings.TrimSpace(os.Getenv("OPTIMAIZE_API_KEY"))
	if expected == "" {
		return nil
	}
	if r.Header.Get("X-API-Key") != expected {
		return &types.WorkError{Status: 401, Message: "Missing or invalid API key."}
	}
	return nil
}

// Handler builds the mux. CORS is applied as a wrapper.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"ok": true, "service": service, "version": version})
	})
	mux.HandleFunc("/api/v1/health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"ok": true, "service": service, "version": version,
			"platform": "win32", "default_backend": sandbox.DefaultBackend})
	})
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/" {
			http.NotFound(w, r)
			return
		}
		s.serveUI(w)
	})

	// /api/v1/work/... is matched manually (stdlib mux has no path params before 1.22 patterns).
	mux.HandleFunc("/api/v1/work/", func(w http.ResponseWriter, r *http.Request) {
		if err := requireAPIKey(r); err != nil {
			writeErr(w, err)
			return
		}
		s.routeWork(w, r)
	})

	return withCORS(mux)
}

var (
	reSandboxItem  = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)$`)
	reExec         = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/exec$`)
	reUsage        = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/usage$`)
	reFiles        = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/files$`)
	reFilesContent = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/files/content$`)
	reFilesRaw     = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/files/raw$`)
	reSnapshot     = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/snapshot$`)
	reKill         = regexp.MustCompile(`^/api/v1/work/sandboxes/([^/]+)/kill$`)
	reRestore      = regexp.MustCompile(`^/api/v1/work/snapshots/([^/]+)/restore$`)
	reRunItem      = regexp.MustCompile(`^/api/v1/work/agent/runs/([^/]+)$`)
	reRunCancel    = regexp.MustCompile(`^/api/v1/work/agent/runs/([^/]+)/cancel$`)
)

func (s *Server) routeWork(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/api/v1/work/backends" && r.Method == "GET":
		writeJSON(w, 200, map[string]any{"backends": s.mgr.ListBackends()})
	case p == "/api/v1/work/runtime-config" && r.Method == "GET":
		writeJSON(w, 200, map[string]any{"policy": s.mgr.Policy()})
	case p == "/api/v1/work/sandboxes" && r.Method == "GET":
		writeJSON(w, 200, map[string]any{"sandboxes": s.mgr.List(), "live": s.mgr.LiveCount(), "max": s.mgr.Policy().MaxConcurrentSandboxes})
	case p == "/api/v1/work/sandboxes" && r.Method == "POST":
		s.createSandbox(w, r)
	case p == "/api/v1/work/snapshots" && r.Method == "GET":
		writeJSON(w, 200, map[string]any{"snapshots": s.mgr.ListSnapshots()})
	case reRestore.MatchString(p) && r.Method == "POST":
		ref := reRestore.FindStringSubmatch(p)[1]
		info, err := s.mgr.Restore(ref)
		if err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, info)
	case p == "/api/v1/work/agent/runs" && r.Method == "POST":
		s.createRun(w, r)
	case p == "/api/v1/work/agent/runs" && r.Method == "GET":
		writeJSON(w, 200, map[string]any{"runs": s.store.List()})
	case reRunCancel.MatchString(p) && r.Method == "POST":
		rid := reRunCancel.FindStringSubmatch(p)[1]
		if run, ok := s.store.Cancel(rid); ok {
			writeJSON(w, 200, run)
		} else {
			writeJSON(w, 404, map[string]string{"detail": "run not found"})
		}
	case reRunItem.MatchString(p) && r.Method == "GET":
		rid := reRunItem.FindStringSubmatch(p)[1]
		if run, ok := s.store.Get(rid); ok {
			writeJSON(w, 200, run)
		} else {
			writeJSON(w, 404, map[string]string{"detail": "run not found"})
		}
	case reExec.MatchString(p) && r.Method == "POST":
		s.exec(w, r, reExec.FindStringSubmatch(p)[1])
	case reUsage.MatchString(p) && r.Method == "GET":
		s.usage(w, reUsage.FindStringSubmatch(p)[1])
	case reFilesContent.MatchString(p) && r.Method == "GET":
		s.filesContent(w, r, reFilesContent.FindStringSubmatch(p)[1])
	case reFilesRaw.MatchString(p) && r.Method == "GET":
		s.filesRaw(w, r, reFilesRaw.FindStringSubmatch(p)[1])
	case reFiles.MatchString(p):
		s.files(w, r, reFiles.FindStringSubmatch(p)[1])
	case reSnapshot.MatchString(p) && r.Method == "POST":
		id := reSnapshot.FindStringSubmatch(p)[1]
		if _, err := s.mgr.Get(id); err != nil {
			writeErr(w, err)
			return
		}
		ref, err := s.mgr.Snapshot(id)
		if err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, map[string]any{"ok": true, "sandbox_id": id, "snapshot_ref": ref})
	case reKill.MatchString(p) && r.Method == "POST":
		id := reKill.FindStringSubmatch(p)[1]
		if err := s.mgr.Kill(id); err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, map[string]any{"ok": true, "sandbox_id": id, "action": "killed"})
	case reSandboxItem.MatchString(p) && r.Method == "GET":
		id := reSandboxItem.FindStringSubmatch(p)[1]
		info, err := s.mgr.Get(id)
		if err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, info)
	case reSandboxItem.MatchString(p) && r.Method == "DELETE":
		id := reSandboxItem.FindStringSubmatch(p)[1]
		if err := s.mgr.Destroy(id); err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, map[string]any{"ok": true, "sandbox_id": id, "action": "destroyed"})
	default:
		http.NotFound(w, r)
	}
}

func (s *Server) createSandbox(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Backend string             `json:"backend"`
		Quota   *types.SandboxQuota `json:"quota"`
		Env     map[string]string  `json:"env"`
	}
	_ = json.NewDecoder(r.Body).Decode(&body)
	var quota *types.SandboxQuota
	if body.Quota != nil {
		base := policy.Get("").DefaultQuota()
		q := base
		if body.Quota.CPURatePct != 0 {
			q.CPURatePct = body.Quota.CPURatePct
		}
		if body.Quota.RAMBytes != 0 {
			q.RAMBytes = body.Quota.RAMBytes
		}
		if body.Quota.MaxProcesses != 0 {
			q.MaxProcesses = body.Quota.MaxProcesses
		}
		if body.Quota.WallClockTimeoutS != 0 {
			q.WallClockTimeoutS = body.Quota.WallClockTimeoutS
		}
		if body.Quota.Network != "" {
			q.Network = body.Quota.Network
		}
		if body.Quota.Integrity != "" {
			q.Integrity = body.Quota.Integrity
		}
		quota = &q
	}
	info, err := s.mgr.Create(body.Backend, quota, body.Env)
	if err != nil {
		writeErr(w, err)
		return
	}
	writeJSON(w, 200, info)
}

func (s *Server) exec(w http.ResponseWriter, r *http.Request, id string) {
	if _, err := s.mgr.Get(id); err != nil {
		writeErr(w, err)
		return
	}
	var body struct {
		Command  any               `json:"command"`
		Cwd      string            `json:"cwd"`
		Env      map[string]string `json:"env"`
		TimeoutS float64           `json:"timeout_s"`
		Stdin    string            `json:"stdin"`
	}
	_ = json.NewDecoder(r.Body).Decode(&body)
	cmd := ""
	switch c := body.Command.(type) {
	case string:
		cmd = c
	case []any:
		parts := make([]string, 0, len(c))
		for _, x := range c {
			parts = append(parts, fmt.Sprint(x))
		}
		cmd = strings.Join(parts, " ")
	}
	res, err := s.mgr.Backend().Exec(id, cmd, body.Cwd, body.Env, body.TimeoutS)
	if err != nil {
		writeErr(w, err)
		return
	}
	out := map[string]any{
		"exit_code": res.ExitCode, "stdout": res.Stdout, "stderr": res.Stderr,
		"duration_s": res.DurationS, "timed_out": res.TimedOut, "killed_by_cap": res.KilledByCap, "ok": res.OK(),
	}
	writeJSON(w, 200, out)
}

func (s *Server) usage(w http.ResponseWriter, id string) {
	if _, err := s.mgr.Get(id); err != nil {
		writeErr(w, err)
		return
	}
	u, err := s.mgr.Backend().Usage(id)
	if err != nil {
		writeErr(w, err)
		return
	}
	writeJSON(w, 200, u)
}

func (s *Server) files(w http.ResponseWriter, r *http.Request, id string) {
	if _, err := s.mgr.Get(id); err != nil {
		writeErr(w, err)
		return
	}
	switch r.Method {
	case "GET":
		path := r.URL.Query().Get("path")
		if path == "" {
			path = "."
		}
		entries, err := s.mgr.Backend().List(id, path)
		if err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, map[string]any{"entries": entries})
	case "POST":
		var body struct {
			Path    string `json:"path"`
			Content string `json:"content"`
		}
		_ = json.NewDecoder(r.Body).Decode(&body)
		entry, err := s.mgr.Backend().WriteFile(id, body.Path, body.Content)
		if err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, entry)
	case "DELETE":
		path := r.URL.Query().Get("path")
		if path == "" {
			writeJSON(w, 400, map[string]string{"detail": "path is required"})
			return
		}
		if err := s.mgr.Backend().Remove(id, path); err != nil {
			writeErr(w, err)
			return
		}
		writeJSON(w, 200, map[string]any{"ok": true, "removed": path})
	default:
		http.NotFound(w, r)
	}
}

func (s *Server) filesContent(w http.ResponseWriter, r *http.Request, id string) {
	if _, err := s.mgr.Get(id); err != nil {
		writeErr(w, err)
		return
	}
	path := r.URL.Query().Get("path")
	if path == "" {
		writeJSON(w, 400, map[string]string{"detail": "path is required"})
		return
	}
	content, err := s.mgr.Backend().ReadFile(id, path)
	if err != nil {
		writeErr(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"path": path, "content": content})
}

func (s *Server) createRun(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Prompt   string `json:"prompt"`
		Scripted bool   `json:"scripted"`
	}
	_ = json.NewDecoder(r.Body).Decode(&body)
	rid := s.engine.StartRun(body.Prompt, body.Scripted)
	run, _ := s.store.Get(rid)
	writeJSON(w, 200, run)
}

func (s *Server) serveUI(w http.ResponseWriter) {
	data, err := os.ReadFile(s.webDir + "/index.html")
	if err != nil {
		w.Header().Set("Content-Type", "text/plain")
		_, _ = io.WriteString(w, "OptimAIze-Work (Go). Web UI not found.")
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	_, _ = w.Write(data)
}

func withCORS(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
		w.Header().Set("Access-Control-Allow-Headers", "*")
		if r.Method == "OPTIONS" {
			w.WriteHeader(204)
			return
		}
		h.ServeHTTP(w, r)
	})
}
