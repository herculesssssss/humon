package config

import (
	"errors"
	"flag"
	"os"
	"strings"
	"time"
)

// Version 为 Agent 版本号，可通过编译参数 -ldflags "-X ...Version=x.y.z" 覆盖。
var Version = "0.2.0"

// LogSourceSpec 定义单个本地服务日志文件采集源（asset_key -> file_path）。
type LogSourceSpec struct {
	AssetKey string
	FilePath string
}

// Config 保存 humon-agent 运行参数（环境变量优先作为默认值，命令行参数可覆盖）。
type Config struct {
	ServerURL          string
	Token              string
	Env                string
	AssetKey           string
	Name               string
	Target             string
	Labels             map[string]string
	Interval           time.Duration
	DiskPath           string
	WatchProcs         []string
	WatchServices      []ServiceSpec
	ServicesFile       string
	LogSources         []LogSourceSpec
	LogFromBeginning   bool
	LogMinLevel        string
	StateFile          string
	CACertFile         string
	InsecureSkipVerify bool
	ShowVersion        bool
	Once               bool
}

// ParseCSV 将逗号分隔列表解析为去空白切片。
func ParseCSV(raw string) []string {
	var out []string
	for _, item := range strings.Split(raw, ",") {
		v := strings.TrimSpace(item)
		if v != "" {
			out = append(out, v)
		}
	}
	return out
}

// ParseLogSources 将 "order-service=/data/logs/order/app.log,pay-service=/data/logs/pay/app.log" 解析为切片。
func ParseLogSources(raw string) []LogSourceSpec {
	var out []LogSourceSpec
	for _, pair := range strings.Split(raw, ",") {
		pair = strings.TrimSpace(pair)
		if pair == "" || !strings.Contains(pair, "=") {
			continue
		}
		parts := strings.SplitN(pair, "=", 2)
		key := strings.TrimSpace(parts[0])
		path := strings.TrimSpace(parts[1])
		if key != "" && path != "" {
			out = append(out, LogSourceSpec{AssetKey: key, FilePath: path})
		}
	}
	return out
}

func envOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envBool(key string, fallback bool) bool {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	return strings.EqualFold(raw, "true") || raw == "1" || strings.EqualFold(raw, "yes")
}

// ParseLabels 将 "role=api,zone=az-a" 解析为键值对。
func ParseLabels(raw string) map[string]string {
	out := make(map[string]string)
	for _, pair := range strings.Split(raw, ",") {
		pair = strings.TrimSpace(pair)
		if pair == "" || !strings.Contains(pair, "=") {
			continue
		}
		parts := strings.SplitN(pair, "=", 2)
		k := strings.TrimSpace(parts[0])
		v := strings.TrimSpace(parts[1])
		if k != "" && v != "" {
			out[k] = v
		}
	}
	return out
}

// Load 从环境变量和命令行参数加载配置。
func Load(args []string) (Config, error) {
	hostname, _ := os.Hostname()
	if hostname == "" {
		hostname = "unknown-host"
	}

	defaultInterval := 15 * time.Second
	if raw := strings.TrimSpace(os.Getenv("HUMON_INTERVAL")); raw != "" {
		if d, err := time.ParseDuration(raw); err == nil && d >= 5*time.Second {
			defaultInterval = d
		}
	}

	fs := flag.NewFlagSet("humon-agent", flag.ContinueOnError)
	serverURL := fs.String("server", envOrDefault("HUMON_SERVER", ""), "Humon server base URL (e.g. https://humon.internal)")
	token := fs.String("token", envOrDefault("HUMON_TOKEN", ""), "Shared agent bearer token")
	env := fs.String("env", envOrDefault("HUMON_ENV", "prod"), "Environment code")
	assetKey := fs.String("asset-key", envOrDefault("HUMON_ASSET_KEY", hostname), "Unique asset key")
	name := fs.String("name", envOrDefault("HUMON_NAME", hostname), "Display name")
	target := fs.String("target", envOrDefault("HUMON_TARGET", ""), "Node target IP or address (auto-detected if empty)")
	labelsRaw := fs.String("labels", envOrDefault("HUMON_LABELS", ""), "Comma-separated labels (e.g. role=api,zone=az-a)")
	interval := fs.Duration("interval", defaultInterval, "Collection interval (minimum 5s)")
	diskPath := fs.String("disk-path", envOrDefault("HUMON_DISK_PATH", ""), "Comma-separated mount paths to monitor (empty = auto-discover all real disks)")
	watchProcsRaw := fs.String("watch-procs", envOrDefault("HUMON_WATCH_PROCS", ""), "Comma-separated process specs: name or alias=cmdline_keyword (e.g. nginx,wy-charge=/data/ecp3-dev/wy-charge)")
	watchServicesRaw := fs.String("watch-services", envOrDefault("HUMON_WATCH_SERVICES", ""), "Comma-separated local services: name:port[:log_path] (e.g. arrangework:9087,wy-charge:8092)")
	servicesFile := fs.String("services-file", envOrDefault("HUMON_SERVICES_FILE", ""), "Optional YAML/JSON file listing local services (name, port, match, health_url, log)")
	logSourcesRaw := fs.String("log-sources", envOrDefault("HUMON_LOG_SOURCES", ""), "Comma-separated local log files (e.g. order-service=/data/logs/order/app.log)")
	logFromBeginning := fs.Bool("log-from-beginning", envBool("HUMON_LOG_FROM_BEGINNING", false), "Read existing log file content from offset 0 on first startup")
	logMinLevel := fs.String("log-min-level", envOrDefault("HUMON_LOG_MIN_LEVEL", "DEBUG"), "Minimum log level to push: DEBUG | INFO | WARN | ERROR")
	stateFile := fs.String("state-file", envOrDefault("HUMON_STATE_FILE", ""), "Path to persist log tail offsets (default: /var/lib/humon-agent/offsets.json)")
	caCertFile := fs.String("ca-cert", envOrDefault("HUMON_CA_CERT", ""), "Optional custom root CA PEM file for intranet HTTPS")
	insecureSkipVerify := fs.Bool("insecure-skip-verify", envBool("HUMON_INSECURE_SKIP_VERIFY", false), "Skip TLS certificate verification for self-signed intranet HTTPS")
	showVersion := fs.Bool("version", false, "Print humon-agent version and exit")
	once := fs.Bool("once", false, "Collect and push once then exit")

	if err := fs.Parse(args); err != nil {
		return Config{}, err
	}

	if *showVersion {
		return Config{ShowVersion: true}, nil
	}

	cfg := Config{
		ServerURL:          strings.TrimRight(strings.TrimSpace(*serverURL), "/"),
		Token:              strings.TrimSpace(*token),
		Env:                strings.TrimSpace(*env),
		AssetKey:           strings.TrimSpace(*assetKey),
		Name:               strings.TrimSpace(*name),
		Target:             strings.TrimSpace(*target),
		Labels:             ParseLabels(*labelsRaw),
		Interval:           *interval,
		DiskPath:           strings.TrimSpace(*diskPath),
		WatchProcs:         ParseCSV(*watchProcsRaw),
		WatchServices:      ParseWatchServices(*watchServicesRaw),
		ServicesFile:       strings.TrimSpace(*servicesFile),
		LogSources:         ParseLogSources(*logSourcesRaw),
		LogFromBeginning:   *logFromBeginning,
		LogMinLevel:        strings.ToUpper(strings.TrimSpace(*logMinLevel)),
		StateFile:          strings.TrimSpace(*stateFile),
		CACertFile:         strings.TrimSpace(*caCertFile),
		InsecureSkipVerify: *insecureSkipVerify,
		Once:               *once,
	}

	if cfg.ServerURL == "" {
		return Config{}, errors.New("HUMON_SERVER or --server is required")
	}
	if cfg.Token == "" {
		return Config{}, errors.New("HUMON_TOKEN or --token is required")
	}
	if cfg.Interval < 5*time.Second {
		cfg.Interval = 5 * time.Second
	}
	return cfg, nil
}
