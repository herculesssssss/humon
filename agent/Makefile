BINARY=humon-agent
PKG=./cmd/humon-agent

.PHONY: test build build-linux-amd64 build-linux-arm64 clean

test:
	go test -v ./...

build:
	mkdir -p bin
	go build -trimpath -ldflags="-s -w" -o bin/$(BINARY) $(PKG)

build-linux-amd64:
	mkdir -p bin
	CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o bin/$(BINARY)-linux-amd64 $(PKG)

build-linux-arm64:
	mkdir -p bin
	CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o bin/$(BINARY)-linux-arm64 $(PKG)

clean:
	rm -rf bin
