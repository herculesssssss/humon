package config

import (
	"os"
	"path/filepath"
	"testing"
)

func TestParseWatchServicesAndAssetKeySeparation(t *testing.T) {
	specs := ParseWatchServices("arrangework:9087, wy-charge:8092:/data/ecp3-dev/wy-charge/logs/app.log, bad:0")
	if len(specs) != 2 {
		t.Fatalf("expected 2 valid service specs, got %d: %+v", len(specs), specs)
	}
	if specs[0].Name != "arrangework" || specs[0].Port != 9087 || specs[0].Host != "127.0.0.1" {
		t.Fatalf("unexpected spec[0]: %+v", specs[0])
	}
	if specs[1].Name != "wy-charge" || specs[1].Port != 8092 || specs[1].LogPath != "/data/ecp3-dev/wy-charge/logs/app.log" {
		t.Fatalf("unexpected spec[1]: %+v", specs[1])
	}

	k1 := BuildServiceAssetKey("prod", "arrangework", "10.1.60.13")
	k2 := BuildServiceAssetKey("prod", "arrangework", "10.1.60.15")
	if k1 == k2 || k1 != "prod:arrangework@10.1.60.13" || k2 != "prod:arrangework@10.1.60.15" {
		t.Fatalf("expected distinct multi-node keys, got %q vs %q", k1, k2)
	}
}

func TestLoadServicesFileYAMLAndJSON(t *testing.T) {
	dir := t.TempDir()

	yamlPath := filepath.Join(dir, "services.yaml")
	yamlBody := `
# prod 10.1.60.15 java services
services:
  - name: arrangework
    port: 9087
    match: /data/ecp3-dev/arrangework
    log: /data/ecp3-dev/arrangework/logs/app.log # inline comment
  - name: nginx
    port: 80
    runtime: "nginx"
    health_url: http://127.0.0.1:80/health
`
	if err := os.WriteFile(yamlPath, []byte(yamlBody), 0o600); err != nil {
		t.Fatalf("write yaml: %v", err)
	}

	gotYAML, err := LoadServicesFile(yamlPath)
	if err != nil {
		t.Fatalf("LoadServicesFile yaml: %v", err)
	}
	if len(gotYAML) != 2 {
		t.Fatalf("expected 2 YAML specs, got %d: %+v", len(gotYAML), gotYAML)
	}
	if gotYAML[0].Name != "arrangework" || gotYAML[0].Match != "/data/ecp3-dev/arrangework" || gotYAML[0].LogPath != "/data/ecp3-dev/arrangework/logs/app.log" {
		t.Fatalf("unexpected yaml[0]: %+v", gotYAML[0])
	}
	if gotYAML[1].Runtime != "nginx" || gotYAML[1].HealthURL != "http://127.0.0.1:80/health" {
		t.Fatalf("unexpected yaml[1]: %+v", gotYAML[1])
	}

	jsonPath := filepath.Join(dir, "services.json")
	jsonBody := `{"services":[{"name":"platform","port":9081,"match":"/data/ecp3-dev/platform"}]}`
	if err := os.WriteFile(jsonPath, []byte(jsonBody), 0o600); err != nil {
		t.Fatalf("write json: %v", err)
	}
	gotJSON, err := LoadServicesFile(jsonPath)
	if err != nil || len(gotJSON) != 1 || gotJSON[0].Name != "platform" || gotJSON[0].Port != 9081 {
		t.Fatalf("unexpected json result: %+v err=%v", gotJSON, err)
	}

	merged := MergeServiceSpecs(ParseWatchServices("arrangework:9087"), gotYAML)
	if len(merged) != 2 || merged[0].Match != "/data/ecp3-dev/arrangework" {
		t.Fatalf("expected file spec to override env spec on dedup, got %+v", merged)
	}
}
