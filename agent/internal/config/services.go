package config

import (
	"encoding/json"
	"fmt"
	"os"
	"strconv"
	"strings"
)

// ServiceSpec 定义宿主机上单个被监控服务实例（服务名 + 端口 + 可选健康路径/进程关键词/日志路径）。
type ServiceSpec struct {
	Name      string `json:"name"`
	Port      int    `json:"port"`
	Host      string `json:"host,omitempty"`       // 本机探测地址，默认 127.0.0.1
	HealthURL string `json:"health_url,omitempty"` // 可选 HTTP 健康检查 URL，不填则做 TCP 端口探测
	Match     string `json:"match,omitempty"`      // 可选进程命令行关键词，用于精准采集该服务 CPU/内存
	LogPath   string `json:"log,omitempty"`        // 可选本地日志路径，直接绑定至同一服务实例资产
	Runtime   string `json:"runtime,omitempty"`    // 运行时标签，默认 java
}

// Normalize 补全默认值并校验必填字段。
func (s ServiceSpec) Normalize() (ServiceSpec, bool) {
	s.Name = strings.TrimSpace(s.Name)
	s.Host = strings.TrimSpace(s.Host)
	s.HealthURL = strings.TrimSpace(s.HealthURL)
	s.Match = strings.TrimSpace(s.Match)
	s.LogPath = strings.TrimSpace(s.LogPath)
	s.Runtime = strings.TrimSpace(s.Runtime)

	if s.Name == "" || s.Port <= 0 || s.Port > 65535 {
		return ServiceSpec{}, false
	}
	if s.Host == "" {
		s.Host = "127.0.0.1"
	}
	if s.Runtime == "" {
		s.Runtime = "java"
	}
	return s, true
}

// BuildServiceAssetKey 按 环境 + 服务名 + 节点IP 生成全局唯一键，天然区分双节点/多节点同名服务。
func BuildServiceAssetKey(env, serviceName, hostIP string) string {
	e := strings.TrimSpace(env)
	if e == "" {
		e = "prod"
	}
	n := strings.TrimSpace(serviceName)
	h := strings.TrimSpace(hostIP)
	if h == "" {
		h = "local"
	}
	return fmt.Sprintf("%s:%s@%s", e, n, h)
}

// ParseWatchServices 解析短格式 "arrangework:9087,wy-charge:8092:/data/ecp3-dev/wy-charge/logs/app.log"。
func ParseWatchServices(raw string) []ServiceSpec {
	var out []ServiceSpec
	for _, item := range strings.Split(raw, ",") {
		item = strings.TrimSpace(item)
		if item == "" {
			continue
		}
		parts := strings.SplitN(item, ":", 3)
		if len(parts) < 2 {
			continue
		}
		port, err := strconv.Atoi(strings.TrimSpace(parts[1]))
		if err != nil || port <= 0 || port > 65535 {
			continue
		}
		spec := ServiceSpec{
			Name: strings.TrimSpace(parts[0]),
			Port: port,
		}
		if len(parts) == 3 {
			extra := strings.TrimSpace(parts[2])
			if extra != "" {
				spec.LogPath = extra
			}
		}
		if norm, ok := spec.Normalize(); ok {
			out = append(out, norm)
		}
	}
	return out
}

func stripYAMLQuotes(val string) string {
	v := strings.TrimSpace(val)
	if len(v) >= 2 {
		if (v[0] == '"' && v[len(v)-1] == '"') || (v[0] == '\'' && v[len(v)-1] == '\'') {
			return v[1 : len(v)-1]
		}
	}
	// 去除非引号内的行尾注释（要求 # 前有空白，避免截断 URL fragment）
	if idx := strings.Index(v, " #"); idx >= 0 {
		v = strings.TrimSpace(v[:idx])
	}
	return v
}

// LoadServicesFile 加载宿主机服务清单文件（同时兼容 JSON 与精简 YAML，零第三方依赖）。
func LoadServicesFile(path string) ([]ServiceSpec, error) {
	rawBytes, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	content := strings.TrimSpace(string(rawBytes))
	if content == "" {
		return nil, nil
	}

	// JSON 自动识别（支持 {"services":[...]} 或 [...]）
	if strings.HasPrefix(content, "{") || strings.HasPrefix(content, "[") {
		var list []ServiceSpec
		if strings.HasPrefix(content, "[") {
			if err := json.Unmarshal(rawBytes, &list); err != nil {
				return nil, fmt.Errorf("parse json services list: %w", err)
			}
		} else {
			var wrapper struct {
				Services []ServiceSpec `json:"services"`
			}
			if err := json.Unmarshal(rawBytes, &wrapper); err != nil {
				return nil, fmt.Errorf("parse json services object: %w", err)
			}
			list = wrapper.Services
		}
		var normalized []ServiceSpec
		for _, item := range list {
			if norm, ok := item.Normalize(); ok {
				normalized = append(normalized, norm)
			}
		}
		return normalized, nil
	}

	// 精简 YAML 解析：支持 services: 下的对象列表（- name / port / host / health_url / match / log / runtime）
	var parsed []ServiceSpec
	var cur *ServiceSpec
	flushCur := func() {
		if cur == nil {
			return
		}
		if norm, ok := cur.Normalize(); ok {
			parsed = append(parsed, norm)
		}
		cur = nil
	}

	assignKV := func(target *ServiceSpec, key, rawVal string) {
		val := stripYAMLQuotes(rawVal)
		switch strings.ToLower(strings.TrimSpace(key)) {
		case "name":
			target.Name = val
		case "port":
			if p, err := strconv.Atoi(val); err == nil {
				target.Port = p
			}
		case "host":
			target.Host = val
		case "health_url", "health":
			target.HealthURL = val
		case "match", "proc_match":
			target.Match = val
		case "log", "log_path":
			target.LogPath = val
		case "runtime", "type":
			target.Runtime = val
		}
	}

	for _, rawLine := range strings.Split(content, "\n") {
		trimmed := strings.TrimSpace(rawLine)
		if trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}
		if trimmed == "services:" {
			continue
		}
		if strings.HasPrefix(trimmed, "- ") || trimmed == "-" {
			flushCur()
			cur = &ServiceSpec{}
			rest := strings.TrimSpace(strings.TrimPrefix(trimmed, "-"))
			if rest != "" {
				if idx := strings.Index(rest, ":"); idx > 0 {
					assignKV(cur, rest[:idx], rest[idx+1:])
				}
			}
			continue
		}
		if cur != nil {
			if idx := strings.Index(trimmed, ":"); idx > 0 {
				assignKV(cur, trimmed[:idx], trimmed[idx+1:])
			}
		}
	}
	flushCur()
	return parsed, nil
}

// MergeServiceSpecs 合并环境变量简写与文件清单，按 name:port 去重（文件配置优先覆盖字段）。
func MergeServiceSpecs(fromEnv, fromFile []ServiceSpec) []ServiceSpec {
	order := make([]string, 0, len(fromEnv)+len(fromFile))
	byKey := make(map[string]ServiceSpec, len(fromEnv)+len(fromFile))
	add := func(spec ServiceSpec) {
		norm, ok := spec.Normalize()
		if !ok {
			return
		}
		key := fmt.Sprintf("%s:%d", strings.ToLower(norm.Name), norm.Port)
		if _, exists := byKey[key]; !exists {
			order = append(order, key)
		}
		byKey[key] = norm
	}
	for _, s := range fromEnv {
		add(s)
	}
	for _, s := range fromFile {
		add(s)
	}
	out := make([]ServiceSpec, 0, len(order))
	for _, k := range order {
		out = append(out, byKey[k])
	}
	return out
}
