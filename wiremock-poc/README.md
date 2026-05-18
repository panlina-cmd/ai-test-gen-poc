# WireMock POC - AI Traffic Replay Testing

## Quick Start

### Option A: Standalone JAR (recommended for recording, works with VPN)

```bash
# 1. Start WireMock (requires Java, no Docker needed)
cd ~/IdeaProjects/ai-test-gen-poc/wiremock-poc
java -jar wiremock.jar --port 8080 --verbose --record-mappings --root-dir .

# 2. (In another terminal) Start recording to fprtckt staging
./scripts/02-record.sh https://fprtckt.fpr.stg-tvlk.cloud

# 3. Send requests through WireMock (proxied to staging)
./scripts/06-sample-request.sh

# 4. Stop recording
./scripts/03-stop-recording.sh

# 5. Test playback (restart WireMock without recording flag)
java -jar wiremock.jar --port 8080 --verbose --root-dir .
./scripts/04-playback-test.sh
```

### Option B: Docker Compose (for playback only, no VPN needed)

```bash
# 1. Start WireMock in Docker
docker compose up -d wiremock

# 2. Test playback with pre-recorded mappings
./scripts/04-playback-test.sh

# 3. Cleanup
docker compose down
```

## Architecture

```
┌─────────────────┐     ┌──────────────┐     ┌─────────────────────┐
│  tested-service │────▶│   WireMock   │────▶│  real staging (opt) │
│   (fprtckt)     │     │  :8080       │     │                     │
└─────────────────┘     └──────────────┘     └─────────────────────┘
                              │
                    ┌─────────┴─────────┐
                    │  mappings/        │  (stub definitions)
                    │  recordings/      │  (response bodies)
                    └───────────────────┘
```

## Modes

### Playback Mode (default)
WireMock serves pre-recorded responses from `mappings/` directory.
No network access to staging required.

### Recording Mode
WireMock proxies requests to real staging, captures request/response pairs,
and saves them as stub mappings for future playback.

## Directory Structure

```
wiremock-poc/
├── docker-compose.yml      # WireMock container config
├── mappings/               # Stub definitions (auto-generated during recording)
├── recordings/             # Response bodies (__files)
└── scripts/
    ├── 01-start.sh         # Start WireMock
    ├── 02-record.sh        # Start recording mode
    ├── 03-stop-recording.sh # Stop recording, save mappings
    ├── 04-playback-test.sh # Verify playback works
    ├── 05-cleanup.sh       # Stop and remove containers
    └── 06-sample-request.sh # Sample fprtckt downstream requests
```

## Key WireMock Admin APIs

| Endpoint | Description |
|----------|-------------|
| `GET /__admin/health` | Health check |
| `GET /__admin/mappings` | List all stubs |
| `POST /__admin/mappings` | Create a stub |
| `POST /__admin/recordings/start` | Start recording |
| `POST /__admin/recordings/stop` | Stop recording |
| `GET /__admin/requests` | List captured requests |
| `POST /__admin/requests/find` | Search requests |
| `DELETE /__admin/mappings` | Reset all stubs |

## Next Steps (AI Test Gen Integration)

1. **Record real traffic** from staging for fprtckt endpoints
2. **AI generates YAML spec** from recorded mappings (assertions, mutations)
3. **Runner executes spec** against WireMock playback
4. **Self-heal** on assertion failure using unmatched request logs
