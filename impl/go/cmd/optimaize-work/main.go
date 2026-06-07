// OptimAIze-Work (Go) entry point. Serves the API + web UI on port 8002.
package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"optimaize-work-go/internal/api"
	"optimaize-work-go/internal/sandbox"
)

func main() {
	port := os.Getenv("OPTIMAIZE_WORK_PORT")
	if port == "" {
		port = "8002"
	}

	// Web UI lives next to the executable (or under impl/go/web when run via `go run`).
	webDir := "web"
	if exe, err := os.Executable(); err == nil {
		cand := filepath.Join(filepath.Dir(exe), "web")
		if _, err := os.Stat(cand); err == nil {
			webDir = cand
		}
	}

	mgr := sandbox.NewManager()
	srv := api.NewServer(mgr, webDir)
	httpServer := &http.Server{Addr: "127.0.0.1:" + port, Handler: srv.Handler()}

	go func() {
		log.Printf("OptimAIze-Work (Go) listening on http://127.0.0.1:%s", port)
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("server error: %v", err)
		}
	}()

	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	<-sig
	log.Println("Shutting down; destroying live sandboxes.")
	mgr.DestroyAll()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	_ = httpServer.Shutdown(ctx)
}
