// Contract tests for the Go implementation: jail, snapshot round-trip,
// action parser, scripted sequence. Run: go test ./...
package sandbox

import (
	"os"
	"path/filepath"
	"testing"
)

func TestJailAllowsRelative(t *testing.T) {
	root := t.TempDir()
	p, err := resolveInJail(root, "src/a.txt")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if filepath.Dir(filepath.Dir(p)) != root && filepath.Dir(p) != filepath.Join(root, "src") {
		t.Fatalf("path not under root: %s", p)
	}
}

func TestJailRejectsParentEscape(t *testing.T) {
	root := t.TempDir()
	if _, err := resolveInJail(root, "../../etc/passwd"); err == nil {
		t.Fatal("expected escape to be rejected")
	}
}

func TestJailRejectsAbsolute(t *testing.T) {
	root := t.TempDir()
	if _, err := resolveInJail(root, `C:\Windows\win.ini`); err == nil {
		t.Fatal("expected absolute path to be rejected")
	}
}

func TestSnapshotRoundTrip(t *testing.T) {
	src := t.TempDir()
	if err := os.MkdirAll(filepath.Join(src, "deep", "nested"), 0o755); err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(src, "a.txt"), []byte("alpha"), 0o644)
	os.WriteFile(filepath.Join(src, "deep", "nested", "b.txt"), []byte("beta"), 0o644)

	zip := filepath.Join(t.TempDir(), "snap.zip")
	if err := SnapshotWorkdir(src, zip); err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	dst := t.TempDir()
	if err := RestoreInto(dst, zip); err != nil {
		t.Fatalf("restore: %v", err)
	}
	if b, _ := os.ReadFile(filepath.Join(dst, "a.txt")); string(b) != "alpha" {
		t.Fatalf("a.txt mismatch: %q", b)
	}
	if b, _ := os.ReadFile(filepath.Join(dst, "deep", "nested", "b.txt")); string(b) != "beta" {
		t.Fatalf("b.txt mismatch: %q", b)
	}
}
