FROM golang:1.22-alpine AS builder
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/humon-agent ./cmd/humon-agent

FROM alpine:3.21
RUN apk add --no-cache ca-certificates
COPY --from=builder /out/humon-agent /usr/local/bin/humon-agent
ENTRYPOINT ["/usr/local/bin/humon-agent"]
