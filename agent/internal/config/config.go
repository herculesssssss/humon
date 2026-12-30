package config

import (
	"errors"
	"flag"
	"os"
	"strings"
	"time"
)

// LogSourceSpec 定义单个本地服务日志文件采集源（asset_key -> file_path）。
type LogSourceSpec struct {
	AssetKey string
	FilePath string
}

// Config 保存 humon-agent 运行参数（环境变量优先作为默认值，命令行参数可覆盖）。
type Config struct {
	ServerURL        string
	Token            string
	Env              string
	AssetKey         string
	Name             string
	Target           string
	Labels           map[string]string
	Interval         time.Duration
	DiskPath         string
	WatchProcs       []string
	LogSources       []LogSourceSpec
	LogFromBeginning bool
	Once             bool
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
	serverURL := fs.String("server", envOrDefault("HUMON_SERVER", ""), "Humon server base URL (e.g. http://10.0.0.10:8000)")
	token := fs.String("token", envOrDefault("HUMON_TOKEN", ""), "Shared agent bearer token")
	env := fs.String("env", envOrDefault("HUMON_ENV", "prod"), "Environment code")
	assetKey := fs.String("asset-key", envOrDefault("HUMON_ASSET_KEY", hostname), "Unique asset key")
	name := fs.String("name", envOrDefault("HUMON_NAME", hostname), "Display name")
	target := fs.String("target", envOrDefault("HUMON_TARGET", ""), "Node target IP or address (auto-detected if empty)")
	labelsRaw := fs.String("labels", envOrDefault("HUMON_LABELS", ""), "Comma-separated labels (e.g. role=api,zone=az-a)")
	interval := fs.Duration("interval", defaultInterval, "Collection interval (minimum 5s)")
	diskPath := fs.String("disk-path", envOrDefault("HUMON_DISK_PATH", ""), "Comma-separated mount paths to monitor (empty = auto-discover all real disks)")
	watchProcsRaw := fs.String("watch-procs", envOrDefault("HUMON_WATCH_PROCS", ""), "Comma-separated critical process names to watch (e.g. java,nginx,mysqld)")
	logSourcesRaw := fs.String("log-sources", envOrDefault("HUMON_LOG_SOURCES", ""), "Comma-separated local log files (e.g. order-service=/data/logs/order/app.log)")
	logFromBeginning := fs.Bool("log-from-beginning", strings.EqualFold(envOrDefault("HUMON_LOG_FROM_BEGINNING", "false"), "true"), "Read existing log file content from offset 0 on first startup")
	once := fs.Bool("once", false, "Collect and push once then exit")

	if err := fs.Parse(args); err != nil {
		return Config{}, err
	}

	cfg := Config{
		ServerURL:        strings.TrimRight(strings.TrimSpace(*serverURL), "/"),
		Token:            strings.TrimSpace(*token),
		Env:              strings.TrimSpace(*env),
		AssetKey:         strings.TrimSpace(*assetKey),
		Name:             strings.TrimSpace(*name),
		Target:           strings.TrimSpace(*target),
		Labels:           ParseLabels(*labelsRaw),
		Interval:         *interval,
		DiskPath:         strings.TrimSpace(*diskPath),
		WatchProcs:       ParseCSV(*watchProcsRaw),
		LogSources:       ParseLogSources(*logSourcesRaw),
		LogFromBeginning: *logFromBeginning,
		Once:             *once,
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
