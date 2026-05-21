# Reticulum Compliance Test Specification — testiculum

Based on exhaustive analysis of `~/reference-reticulum/RNS/` core modules and interfaces.

---

## Table of Contents

1. [Module-by-Module API Reference](#1-module-by-module-api-reference)
2. [Edge Cases, Failure Modes & Invariants](#2-edge-cases-failure-modes--invariants)
3. [Required New RTCP Opcodes](#3-required-new-rtcp-opcodes)
4. [Test Cases by Category](#4-test-cases-by-category)

---

## 1. Module-by-Module API Reference

### 1.1 `RNS/__init__.py` — Module Globals & Utilities

**Functions:**
| Function | Purpose |
|---|---|
| `loglevelname(level)` | Returns log level string for numeric level |
| `version()` | Returns `__version__` |
| `host_os()` | Returns platform identifier |
| `timestamp_str(time_s)` | Formats timestamp with `logtimefmt` |
| `precise_timestamp_str(time_s)` | Sub-millisecond precision timestamp |
| `sl(level=3)` | Shorthand for `loglevel >= level` |
| `log(msg, level, _override_destination, pt)` | Central logging: stdout/file/callback |
| `rand()` | Returns random float [0, 1) from instance RNG |
| `trace_exception(e)` | Logs formatted traceback |
| `hexrep(data, delimit)` | Hex representation with colons |
| `prettyhexrep(data)` | `<hex>` with no delimiters |
| `prettyspeed(num, suffix)` | Human-readable speed |
| `prettysize(num, suffix)` | Human-readable size |
| `prettyfrequency(hz, suffix, d, lpf)` | Human-readable frequency |
| `prettydistance(m, suffix)` | Human-readable distance |
| `prettytime(time, verbose, compact)` | Human-readable time |
| `prettyshorttime(time, verbose, compact)` | Sub-second pretty time |
| `phyparams()` | Prints physical layer parameters |
| `panic()` | Calls `os._exit(255)` |
| `exit(code=0)` | Calls `Reticulum.exit_handler()` then `os._exit(code)` |
| `_detach_stdout()` | Redirects stdout/stderr to `/dev/null` |

**Classes:**
| Class | Purpose |
|---|---|
| `Profiler` | Context-manager performance profiler; nested, thread-safe, tag-based |

**Module Constants:** `LOG_NONE=-1` through `LOG_EXTREME=7`, `LOG_STDOUT=0x91`, `LOG_FILE=0x92`, `LOG_CALLBACK=0x93`, `LOG_MAXSIZE=5MB`

### 1.2 `RNS/Reticulum.py` — Core Singleton

**Class: `Reticulum`**

**Class Constants:**
| Constant | Value | Purpose |
|---|---|---|
| `MTU` | 500 | Global MTU |
| `LINK_MTU_DISCOVERY` | True | Enable auto link MTU discovery |
| `MAX_QUEUED_ANNOUNCES` | 16384 | Max queued announce overflow |
| `QUEUED_ANNOUNCE_LIFE` | 86400s | Max announce queue lifetime |
| `ANNOUNCE_CAP` | 2% | Max % interface BW for announces |
| `MINIMUM_BITRATE` | 5 bps | Floor for link establishment |
| `DEFAULT_PER_HOP_TIMEOUT` | 6s | Per-hop timeout |
| `TRUNCATED_HASHLENGTH` | 128 bits | Truncated hash length |
| `HEADER_MINSIZE/MAXSIZE` | Struct | Header overhead calcs |
| `IFAC_MIN_SIZE` | 1 | Min IFAC size in bytes |
| `IFAC_SALT` | 32 bytes | HKDF salt for interface keys |
| `MDU` | calc | Max data unit = MTU - header |
| `RESOURCE_CACHE` | 24h | Resource cache TTL |
| `JOB_INTERVAL` | 5 min | Background job interval |
| `CLEAN_INTERVAL` | 15 min | Cache clean interval |
| `PERSIST_INTERVAL` | 12h | Data persist interval |
| `GRACIOUS_PERSIST_INTERVAL` | 5 min | Grace period persist interval |

**Static Properties/Methods:**
| Method | Return | Purpose |
|---|---|---|
| `__instance` | Reticulum | Singleton instance reference |
| `exit_handler()` | void | Shutdown: detach interfaces, persist, exit |
| `sigint_handler(signal, frame)` | void | SIGINT → detach + exit |
| `sigterm_handler(signal, frame)` | void | SIGTERM → detach + exit |
| `get_instance()` | Reticulum | Singleton accessor |
| `get_interface_stats()` | dict | Interface statistics aggregation |
| `get_path_table(max_hops)` | list | Path table dump |
| `get_rate_table()` | list | Announce rate table dump |
| `drop_path(destination)` | bool | Expire a path |
| `drop_all_via(transport_hash)` | int | Drop all paths via transport |
| `drop_announce_queues()` | bool | Clear announce queues |
| `get_next_hop_if_name(destination)` | str | Next hop interface name |
| `get_next_hop(destination)` | bytes | Next hop identity hash |
| `get_first_hop_timeout(destination)` | float | First hop timeout |
| `get_link_count()` | int | Active link count |
| `get_packet_rssi(packet_hash)` | int/None | Packet RSSI |
| `get_packet_snr(packet_hash)` | int/None | Packet SNR |
| `get_packet_q(packet_hash)` | int/None | Packet quality |
| `halt_interface(interface)` | void | (stub) |
| `resume_interface(interface)` | void | (stub) |
| `reload_interface(interface)` | void | (stub) |
| `get_blackholed_identities()` | dict | Blackholed identity map |
| `blackhole_identity(identity_hash, until, reason)` | bool | Add blackhole entry |
| `unblackhole_identity(identity_hash)` | bool | Remove blackhole entry |
| `should_use_implicit_proof()` | bool | Implicit proof enabled? |
| `transport_enabled()` | bool | Transport mode? |
| `link_mtu_discovery()` | bool | Link MTU discovery enabled? |
| `remote_management_enabled()` | bool | Remote mgmt enabled? |
| `probe_destination_enabled()` | bool | Probe responses enabled? |
| `required_discovery_value()` | int | Min discovery stamp value |
| `publish_blackhole_enabled()` | bool | Blackhole publishing? |
| `blackhole_sources()` | list | Blackhole source identity hashes |
| `discovered_interfaces()` | list | InterfaceDiscovery listing |
| `interface_discovery_sources()` | list | Interface discovery source hashes |
| `should_autoconnect_discovered_interfaces()` | bool | Autoconnect enabled? |
| `max_autoconnected_interfaces()` | int | Autoconnect cap |

**Instance Methods:**
| Method | Purpose |
|---|---|
| `__init__(configdir, loglevel, logdest, verbosity, require_shared_instance, shared_instance_type)` | Bootstrap Reticulum: config dir detection, storage dirs, config load, interface synthesis, shared instance setup, signal handlers |
| `_synthesize_interface(config, name, instance_init)` | Factory: parses config section → interface type, mode, rate, ifac params → instantiate + post_init |
| `_add_interface(interface, ...)` | Programmatic interface addition |
| `_default_ar_target/penalty/grace()` | Fallback rate limit defaults |
| `_default_ic_*()` | Default ingress control params |
| `_should_persist_data(background)` | Graceful persist trigger |
| `__persist_data(background)` | Persist transport + identity data |
| `__clean_caches(background)` | Clean resource + packet caches |
| `__create_default_config()` | Write default config to disk |
| `rpc_loop()` | RPC listener for shared instance |
| `get_rpc_client()` | RPC connection to shared instance |
| `_used_destination_data(hash)` | Shared instance RPC or local |
| `_retain_destination_data(hash)` | Retain destination data |
| `_unretain_destination_data(hash)` | Unretain destination data |
| `_retain_identity(hash)` | Retain identity |

**Config Loading:** ConfigObj from `configdir/config`. Sections: `[reticulum]`, `[logging]`, `[interfaces]`. Default created if missing.

**Shared Instance Architecture:**
- First instance → `LocalServerInterface` → shared instance
- Subsequent instances → `LocalClientInterface` → connect to shared
- RPC over TCP or AF_UNIX sockets
- Falls through to standalone if shared unavailable

### 1.3 `RNS/Interfaces/Interface.py` — Base Interface

**Class: `Interface`**

**Mode Constants:** `MODE_FULL=0x01`, `MODE_POINT_TO_POINT=0x02`, `MODE_ACCESS_POINT=0x03`, `MODE_ROAMING=0x04`, `MODE_BOUNDARY=0x05`, `MODE_GATEWAY=0x06`

**Properties:**
| Property | Default | Purpose |
|---|---|---|
| `IN`/`OUT`/`FWD`/`RPT` | False | Direction flags |
| `name` | None | Interface name |
| `rxb`/`txb` | 0 | RX/TX byte counters |
| `created` | time.time() | Creation timestamp |
| `detached` | False | Detached flag |
| `online` | False | Online state |
| `bitrate` | 62500 | Configured bitrate |
| `HW_MTU` | None | Hardware MTU |
| `supports_discovery` | False | Discovery support flag |
| `discoverable` | False | Is discoverable |
| `last_discovery_announce` | 0 | Last discovery announce time |
| `bootstrap_only` | False | Bootstrap interface |
| `parent_interface` | None | Parent for spawned interfaces |
| `spawned_interfaces` | None | List of spawned children |
| `ingress_control` | True | Ingress control enabled |
| `phy_keepalive` | False | Physical keepalive |
| `ic_burst_active` | False | Ingress control burst state |
| `held_announces` | {} | Held announce packets |

**Methods:**
| Method | Purpose |
|---|---|
| `__init__()` | Initialize base properties, deque for frequency tracking |
| `get_hash()` | Identity full_hash of str(self) |
| `should_ingress_limit()` | Check whether ingress limiting should activate |
| `should_ingress_limit_pr()` | Check path request ingress limiting |
| `should_egress_limit_pr()` | Check path request egress limiting |
| `optimise_mtu()` | Auto-set HW_MTU based on bitrate |
| `age()` | Seconds since creation |
| `hold_announce(announce_packet)` | Hold announce during burst |
| `process_held_announces()` | Release lowest-hops held announces |
| `received_announce(from_spawned)` | Record incoming announce timestamp |
| `sent_announce(from_spawned)` | Record outgoing announce timestamp |
| `received_path_request(from_spawned)` | Record incoming PR timestamp |
| `sent_path_request(from_spawned)` | Record outgoing PR timestamp |
| `incoming_announce_frequency()` | Hz of incoming announces |
| `outgoing_announce_frequency()` | Hz of outgoing announces |
| `incoming_pr_frequency()` | Hz of incoming path requests |
| `outgoing_pr_frequency()` | Hz of outgoing path requests |
| `process_announce_queue()` | Rate-limited announce TX from queue |
| `final_init()` | Post-registration init hook |
| `detach()` | Cleanup hook |
| `get_config_obj(config_in)` | Static: parse ConfigObj or dict |

**Ingress Control Architecture:**
- Sliding window frequency deques (48 samples)
- Burst detection: if incoming freq > threshold → activate burst
- During burst, new announces are held
- Held announces released at `ic_held_release_interval`
- Frequency threshold doubles for new interfaces (first `IC_NEW_TIME` = 2h)

### 1.4 `RNS/Interfaces/UDPInterface.py`

**Class: `UDPInterface(Interface)`**
- HW_MTU: 1064, BITRATE_GUESS: 10 Mbps
- Single UDP socket (socketserver.UDPServer)
- Config: device, port, listen_ip/port, forward_ip/port
- Supports broadcast via SO_BROADCAST
- Online=true when bind succeeds
- IN=true always when bound, OUT configured by post_init
- **No reconnect logic**

**Helper: `UDPInterfaceHandler(BaseRequestHandler)`** → calls `process_incoming`

### 1.5 `RNS/Interfaces/TCPInterface.py`

**Classes:**
- `TCPInterface` — base class holder (HW_MTU=262144)
- `HDLC` — static escape/unescape (PPP-like framing)
- `KISS` — static escape/unescape (KISS framing)
- `ThreadingTCPServer` & `ThreadingTCP6Server` — threaded server mixins
- `TCPClientInterface(Interface)` — outbound TCP
- `TCPServerInterface(Interface)` — inbound TCP server
- `TCPInterfaceHandler(BaseRequestHandler)` — per-connection handler

**TCPClientInterface Properties:**
| Property | Purpose |
|---|---|
| `RECONNECT_WAIT=5` | Reconnect interval |
| `RECONNECT_MAX_TRIES=None` | Unlimited by default |
| `TCP_USER_TIMEOUT=24` | TCP keepalive params |
| `INITIAL_CONNECT_TIMEOUT=5` | Connect timeout |
| `SYNCHRONOUS_START=True` | Block on initial connect |
| `kiss_framing` | KISS vs HDLC framing |
| `i2p_tunneled` | I2P tunnel flag |
| `initiator` | Whether this side initiated |
| `reconnecting` | Reconnect in progress |
| `never_connected` | Never connected flag |

**TCPServerInterface Properties:**
| Property | Purpose |
|---|---|
| `clients` (property) | Number of spawned peers |
| `spawned_interfaces` | List of spawned TCPClientInterfaces |
| `supports_discovery=True` | Discoverable server |

### 1.6 `RNS/Interfaces/AutoInterface.py`

**Classes:**
- `AutoInterface(Interface)` — main multicast peer discovery
- `AutoInterfacePeer(Interface)` — per-peer spawned sub-interface
- `AutoInterfaceHandler(BaseRequestHandler)` — UDP handler

**AutoInterface Properties:**
| Property | Purpose |
|---|---|
| `HW_MTU=1196`, `FIXED_MTU=True` | Fixed MTU |
| `DEFAULT_DISCOVERY_PORT=29716` | Multicast discovery port |
| `DEFAULT_DATA_PORT=42671` | Data port |
| `DEFAULT_GROUP_ID=b"reticulum"` | Multicast group |
| `SCOPE_LINK/SITE/GLOBAL/etc` | IPv6 scope IDs |
| `peers` | Dict: addr → [ifname, last_heard, last_outbound] |
| `adopted_interfaces` | Dict: ifname → link-local addr |
| `interface_servers` | Dict: ifname → UDPServer |
| `multicast_echoes` | Dict: ifname → last echo time |
| `spawned_interfaces` | Dict: addr → AutoInterfacePeer |
| `carrier_changed` | Flag for interface change detection |

**Mechanism:**
1. Enumerates system interfaces (skips lo0, awdl0, etc.)
2. Binds multicast + unicast IPv6 sockets per interface
3. Sends periodic discovery tokens on multicast
4. Receives discovery tokens → `add_peer()` → spawns `AutoInterfacePeer`
5. Peer jobs: timeout removal, reverse peering, link-local address refresh, multicast echo timeout

### 1.7 `RNS/Interfaces/LocalInterface.py`

**Classes:**
- `LocalClientInterface(Interface)` — shared instance client
- `LocalServerInterface(Interface)` — shared instance server
- `LocalInterfaceHandler(BaseRequestHandler)` — TCP handler

**LocalClientInterface:**
- Connects via TCP (127.0.0.1:port) or AF_UNIX socket
- Uses HDLC framing
- Supports epoll backend
- Reconnect on disconnect
- Android sleep pause support
- Force bitrate simulation for testing

**LocalServerInterface:**
- Binds TCP or AF_UNIX listener
- Spawns LocalClientInterface per connection
- Delegate IN/OUT to spawned children

### 1.8 `RNS/Interfaces/BackboneInterface.py`

**Classes:**
- `BackboneInterface(Interface)` — Linux-only epoll-based TCP server
- `BackboneClientInterface(Interface)` — epoll-based TCP client
- `HDLC` — framing helper

**BackboneInterface Properties:**
- `HW_MTU=1048576`, `AUTOCONFIGURE_MTU=True`
- Static `epoll` instance, shared across all backbone interfaces
- `listener_filenos`, `spawned_interface_filenos` — static fd maps
- `ic_burst_active/activated` — properties that aggregate across spawned children
- Linux-only (OSError on other platforms)

**BackboneClientInterface:**
- Uses epoll via BackboneInterface static methods
- HDLC framing via transmit_buffer
- Reconnect with max_tries support

### 1.9 `RNS/Interfaces/KISSInterface.py`

**Class: `KISSInterface(Interface)`**
- HW_MTU=564, BITRATE_GUESS=1200
- Requires pyserial
- KISS framing with preamble, txtail, persistence, slottime
- Flow control via KISS CMD_READY
- Beacon (ID) support
- Interface queue for flow control
- Reconnect on serial error
- `should_ingress_limit()` → False

### 1.10 `RNS/Interfaces/AX25KISSInterface.py`

**Class: `AX25KISSInterface(Interface)`**
- Same base as KISS + AX.25 header (16 bytes)
- Adds: callsign, SSID, destination callsign
- AX.25 UI-frame header prepended/stripped
- PID_NOLAYER3=0xF0, CTRL_UI=0x03
- CRC NOT verified (AX25.CRC_CORRECT defined but unused)

### 1.11 `RNS/Interfaces/PipeInterface.py`

**Class: `PipeInterface(Interface)`**
- HW_MTU=1064, BITRATE_GUESS=1 Mbps
- Launches subprocess via `subprocess.Popen`
- HDLC framing over stdin/stdout
- Respawn delay configurable
- Reconnect on subprocess termination

### 1.12 `RNS/Interfaces/SerialInterface.py`

**Class: `SerialInterface(Interface)`**
- HW_MTU=564
- Requires pyserial
- Raw HDLC framing (no KISS, no AX.25)
- Bitrate = serial speed
- Reconnect on serial error
- `should_ingress_limit()` → False

### 1.13 `RNS/Interfaces/RNodeInterface.py`

**Class: `RNodeInterface(Interface)`**
- HW_MTU=508
- KISS protocol extensions: frequency, bandwidth, TX power, SF, CR, radio state, lock
- Supports serial, BLE (ble://), TCP (tcp://) transports
- Hardware detection via CMD_DETECT
- Firmware version check (≥1.52)
- Statistics: RSSI, SNR, airtime, channel load, noise floor, battery, temperature
- External framebuffer display support
- Frequency range: 137 MHz – 3 GHz, BW: 7.8 kHz – 1.625 MHz, SF: 5-12, CR: 5-8
- Airtime limits (short/long)
- Reconnect with expiry

### 1.14 `RNS/Interfaces/RNodeMultiInterface.py`

**Class: `RNodeMultiInterface(Interface)`**
- HW_MTU=508
- Multi-subinterface variant of RNode (up to 11 virtual ports)
- Requires firmware ≥ 1.74
- KISS CMD_INTERFACES, CMD_SEL_INT for subinterface selection
- Creates per-vport RNodeSubInterface instances
- Each subinterface gets independent radio params

### 1.15 `RNS/Interfaces/WeaveInterface.py`

**Class: `WDCL`** — Serial connection to Weave hardware
- HDLC framing, custom WDCL protocol
- Device discovery, endpoint packet routing
- Supports Android (usbserial4a), Linux, macOS, Windows serial

**Class: `Evt`** — Event type constants for Weave hardware events

### 1.16 `RNS/Interfaces/I2PInterface.py`

**Classes:**
- `I2PController` — manages I2P SAM tunnels
- `I2PInterface(Interface)` — I2P server endpoint
- `I2PInterfacePeer(Interface)` — I2P client connection

**I2PController:**
- asyncio event loop per instance
- SAM bridge: client_tunnel, server_tunnel
- Destination key file persistence
- Tunnel state tracking with retry

**I2PInterface:**
- HW_MTU=1064, BITRATE_GUESS=10 Mbps
- Server tunnel setup via I2PController
- b32 base32 address tracking

**I2PInterfacePeer:**
- Client tunnel via I2PController
- Watchdog: stale detection, keepalive via HDLC flags, tunnel state machine (INIT/ACTIVE/STALE)
- TCP-like connect/reconnect

### 1.17 `RNS/Channel.py` — Multi-Channel Architecture

**Classes:**
| Class | Purpose |
|---|---|
| `SystemMessageTypes(IntEnum)` | System message type codes |
| `ChannelOutletBase(ABC, Generic[TPacket])` | Abstract transport layer for Channel |
| `CEType(IntEnum)` | ChannelException type codes |
| `ChannelException(Exception)` | Channel exception with type code |
| `MessageState(IntEnum)` | Message lifecycle states |
| `MessageBase(ABC)` | Base type for channel messages |
| `Envelope` | Internal message wrapper with sequence + retry |
| `Channel(contextlib.AbstractContextManager)` | Reliable bi-directional message delivery |
| `LinkChannelOutlet(ChannelOutletBase)` | ChannelOutlet over RNS.Link |

**Channel Architecture:**
- Multi-message, reliable, bi-directional
- Sliding window flow control: window adjusts based on RTT
- Window sizes: SLOW=5 (RTT>1.45s), MEDIUM=12 (RTT>0.75s), FAST=48 (RTT<0.18s)
- Speed ramping: FAST_RATE_THRESHOLD=10 consecutive rounds
- Sequence numbers: 16-bit, modular (SEQ_MODULUS=65536)
- Max 5 retries per message
- Exponential backoff: timeout = 1.5^tries * max(rtt*2.5, 0.025) * (ring_len+1.5)
- Context manager: `with link.get_channel() as chan:`

**Channel Methods:**
| Method | Purpose |
|---|---|
| `register_message_type(cls)` | Register message class for RX |
| `_register_message_type(cls, is_system_type)` | Internal registration with validation |
| `add_message_handler(callback)` | Add RX callback |
| `remove_message_handler(callback)` | Remove RX callback |
| `is_ready_to_send()` | Check window availability |
| `send(message)` | Send message (raises if not ready or too big) |
| `_receive(raw)` | RX handler: unpack, reorder, deliver |
| `_shutdown()` | Clear callbacks + rings |
| `_clear_rings()` | Clear TX/RX rings |
| `_packet_delivered(packet)` | Delivery callback → window growth |
| `_packet_timeout(packet)` | Retry or teardown |
| `mdu` (property) | MDU = outlet.mdu - 6 |

### 1.18 `RNS/Discovery.py` — Peer Discovery

**Classes:**
| Class | Purpose |
|---|---|
| `InterfaceAnnouncer` | Periodically announces interface info |
| `InterfaceAnnounceHandler` | Receives and validates discovery announces |
| `InterfaceDiscovery` | Manages discovered interface persistence + autoconnect |
| `BlackholeUpdater` | Periodically fetches blackhole lists from sources |

**InterfaceAnnouncer:**
- JOB_INTERVAL=60s, DEFAULT_STAMP_VALUE=14
- DISCOVERABLE_INTERFACE_TYPES: BackboneInterface, TCPServerInterface, TCPClientInterface, RNodeInterface, WeaveInterface, I2PInterface, KISSInterface
- Uses LXMF LXStamper for proof-of-work stamps
- Per-interface announce: frequency, bandwidth, SF, CR, coordinates, reachable_on
- Stamp caching to avoid recomputation
- Optional encryption via network identity

**InterfaceAnnounceHandler:**
- FLAG_SIGNED=0x01, FLAG_ENCRYPTED=0x02
- Validates stamp proof-of-work
- Validates field types (transport bool, lat/lon/height float/None)
- Generates config_entry string for auto-connect

**InterfaceDiscovery:**
- Persistence to `storage/discovery/interfaces/` via msgpack
- Thresholds: UNKNOWN=24h, STALE=72h, REMOVE=7d
- MONITOR_INTERVAL=5s, DETACH_THRESHOLD=12 (60s)
- Autoconnect types: BackboneInterface, TCPServerInterface
- Monitor job: track online/offline, detach stale, manage bootstrap fallback
- Reconnect on `autoconnect_count < max_autoconnected`

**BlackholeUpdater:**
- INITIAL_WAIT=20s, JOB_INTERVAL=60s, UPDATE_INTERVAL=1h
- Establishes Link to blackhole source, requests `/list`
- Persists blackhole lists to storage

### 1.19 `RNS/Resolver.py` — Name Resolution

**Class: `Resolver`**
- Stub: `resolve_identity(full_name)` — currently `pass` (no-op)

---

## 2. Edge Cases, Failure Modes & Invariants

### 2.1 Reticulum Core
| # | Edge Case | Behavior |
|---|---|---|
| E01 | Double init of Reticulum | Raises `OSError("Attempt to reinitialise...")` |
| E02 | Config file parse failure | Logs critical, calls `RNS.panic()` → `os._exit(255)` |
| E03 | No config file, no configdir | Creates default config, then `apply_config` |
| E04 | Storage dir creation failure | Implicit OS error, no explicit handling |
| E05 | Shared instance unavailable, require_shared=True | Raises `SystemError` |
| E06 | Shared instance port conflict | Falls back to LocalClientInterface or standalone |
| E07 | RPC connection failure on shared instance | Logs error, returns `False` for operations |
| E08 | Duplicate interface name in config | Logs error, `RNS.panic()` |
| E09 | External interface module not found | Logs error, skips |
| E10 | External interface module init failure | Logs error + trace, no panic |
| E11 | Log file write failure | Overrides destination to stdout for future logs |
| E12 | Log callback failure | Overrides destination to stdout |

### 2.2 Interfaces — General
| # | Edge Case | Behavior |
|---|---|---|
| E13 | Interface creation exception | `_synthesize_interface` logs, calls `RNS.panic()` |
| E14 | Unknown interface type | Logs "Could not locate external interface module" |
| E15 | online=False but process_outgoing called | Dropped (per-interface handling varies) |
| E16 | Announce queue overflow | Drops oldest entries beyond `MAX_QUEUED_ANNOUNCES` |
| E17 | Announce queue life expiry | Drops entries older than `QUEUED_ANNOUNCE_LIFE` |
| E18 | Ingress burst while interface new (age < IC_NEW_TIME) | Higher frequency threshold applied |
| E19 | Held announces full | Replaces existing held announce for same dest hash |
| E20 | bitrate < MINIMUM_BITRATE (5 bps) | Link establishment will fail |
| E21 | MTU < Reticulum.MTU | Link MTU enforcement; packet may be dropped by Transport |

### 2.3 UDP Interface
| # | Edge Case | Behavior |
|---|---|---|
| E22 | Bind failure | online stays False, no error raised |
| E23 | Sendto failure | Logs error, continues |
| E24 | No forward_ip configured | No outgoing capability |

### 2.4 TCP Interfaces
| # | Edge Case | Behavior |
|---|---|---|
| E25 | Initial connect failure | Async reconnect thread started |
| E26 | Connection drop mid-session | Initiator → reconnect; non-initiator → teardown |
| E27 | Max reconnect tries exceeded | `teardown()`, logs error |
| E28 | Socket shutdown failure on detach | Logs error, continues |
| E29 | Socket close failure on detach | Logs error, continues |
| E30 | recv returns empty → non-initiator | `teardown()` |
| E31 | recv returns empty → initiator | `reconnect()` |
| E32 | Send failure during read_loop | `teardown()` |
| E33 | Duplicate socket close | Nested try/except |
| E34 | TCPServerInterface bind failure (IPv6) | Logs + raises SystemError |

### 2.5 AutoInterface
| # | Edge Case | Behavior |
|---|---|---|
| E35 | No suitable interfaces found | Logs warning, provides no connectivity |
| E36 | Peer authentication hash mismatch | Logs debug, ignores peer |
| E37 | Multicast echo timeout → carrier lost | Sets carrier_changed=True, logs warning |
| E38 | Link-local address changes | Replaces adopted addr, restarts UDP server |
| E39 | Self-peer detection (own link-local addr in peers/multicast_echo) | Updates echo timestamp, no duplicate peer |
| E40 | Multi-interface deque dedup | Prevents processing same data on multiple interfaces within 0.75s TTL |

### 2.6 KISS/Serial Interfaces
| # | Edge Case | Behavior |
|---|---|---|
| E41 | pyserial not installed | Logs critical, panics |
| E42 | Port open failure | Raises exception up to synthesizer |
| E43 | Serial read error → readLoop exit | Reconnect_port background loop |
| E44 | Flow control timeout (5s) | Auto-unlock, logs warning |
| E45 | Framing timeout (100ms idle) | Drops partial frame |
| E46 | Serial write partial | Raises IOError |
| E47 | AX.25 missing callsign | ValueError |
| E48 | AX.25 invalid SSID (not 0-15) | ValueError |

### 2.7 Pipe Interface
| # | Edge Case | Behavior |
|---|---|---|
| E49 | Subprocess spawn failure | Raises, reconnect loop |
| E50 | Subprocess terminates | readLoop exits, reconnect_pipe |
| E51 | No command configured | ValueError |

### 2.8 RNode Interface
| # | Edge Case | Behavior |
|---|---|---|
| E52 | Configuration validation failure (freq, BW, SF, CR, power range) | Logs error, raises ValueError |
| E53 | Radio parameters don't match after init | Logs error, `serial.close()` |
| E54 | Detect timeout (serial, TCP, BLE) | Logs error, serial.close() |
| E55 | Hardware error reporting (KISS CMD_ERROR) | Logged and tracked |
| E56 | BLE/TCP connection timeout | Reconnect loop |
| E57 | Android platform detection | Raises SystemError (use Android variant instead) |

### 2.9 RNodeMultiInterface
| # | Edge Case | Behavior |
|---|---|---|
| E58 | No subinterfaces configured | ValueError |
| E59 | No subinterfaces enabled | ValueError |
| E60 | Invalid virtual port reference | ValueError |
| E61 | Subinterface index out of range | KeyError on subinterface_types |

### 2.10 I2P Interface
| # | Edge Case | Behavior |
|---|---|---|
| E62 | SAM address unreachable | ConnectionRefusedError → retry |
| E63 | Tunnel setup failure (CantReachPeer, DuplicatedDest, etc.) | Logged specifically, retry |
| E64 | I2P tunnel unresponsive (watchdog) | Stale state, keepalive, teardown if >I2P_READ_TIMEOUT |
| E65 | No event loop available | Busy wait until loop appears |

### 2.11 Channel
| # | Edge Case | Behavior |
|---|---|---|
| E66 | MessageType = None | Raises ChannelException(ME_NO_MSG_TYPE) |
| E67 | MessageType ≥ 0xf000 (non-system) | Raises ChannelException(ME_INVALID_MSG_TYPE) |
| E68 | Message class not subclass of MessageBase | Raises ChannelException(ME_INVALID_MSG_TYPE) |
| E69 | Packed message > outlet.mdu | Raises ChannelException(ME_TOO_BIG) |
| E70 | send() when window full | Raises ChannelException(ME_LINK_NOT_READY) |
| E71 | Retry count exceeded (5) | Shutdown + outlet.timed_out() → link.teardown() |
| E72 | Duplicate sequence number in receive | Logged, ignored |
| E73 | Unknown message type in receive envelope | ChannelException(ME_NOT_REGISTERED) |
| E74 | Sequence number wrap-around (SEQ_MODULUS=65536) | Modular arithmetic with half-range wrap detection |
| E75 | Channel constructor with RTT > RTT_SLOW | Window=1, no flow control |

### 2.12 Discovery
| # | Edge Case | Behavior |
|---|---|---|
| E76 | LXMF module not installed | Logs critical, panics |
| E77 | Stamp validation failure | Logs debug, ignore |
| E78 | Stamp value below required | Logs debug, ignore |
| E79 | Unauthorized identity hash | Logs debug, ignore (if discovery_sources configured) |
| E80 | Discovered interface data file corrupt | Logs warning, skips |
| E81 | Autoconnect to already-existing interface | Logs debug, no-op |

### 2.13 Invariants
| # | Invariant |
|---|---|
| I01 | `Reticulum.__instance` is singleton; a second init raises OSError |
| I02 | Every interface has a unique non-empty `name` across all interfaces |
| I03 | Every interface has an `.online` boolean reflecting current connectivity |
| I04 | `Reticulum.MTU == 500` is the global constant; all peers must agree |
| I05 | `ifac_size >= IFAC_MIN_SIZE` (1 byte) |
| I06 | Channel sequence numbers wrap at 65536; half-range (32768) determines recency |
| I07 | Channel MDU = outlet MDU - 6 bytes (msgtype 2 + sequence 2 + length 2) |
| I08 | RTT categorization: FAST ≤ 0.18s, MEDIUM ≤ 0.75s, SLOW ≤ 1.45s |
| I09 | Window bounds: WINDOW_MIN=2, WINDOW_FLEXIBILITY=4 minimum delta between max/min |
| I10 | Resolver is a stub (resolve_identity is a no-op) |

---

## 3. Required New RTCP Opcodes

Based on the analysis, the following new opcodes are needed to exercise all behaviors:

### 3.1 Configuration & Control
| Opcode | Purpose | Parameters |
|---|---|---|
| `set_config` | Write config section to RNS config | `{"section": "...", "entries": {...}}` |
| `get_config` | Read a config value | `{"path": "reticulum.enable_transport"}` |
| `get_instance_info` | Get singleton state | — |
| `reload` | Trigger interface reload | `{"interface": "..."}` |
| `reinit` | Full Reticulum restart | — |

### 3.2 Interface Lifecycle
| Opcode | Purpose | Parameters |
|---|---|---|
| `add_interface` | Add interface programmatically | `{"type": "...", "config": {...}}` |
| `remove_interface` | Remove interface by name/hash | `{"name": "..."}` |
| `list_interfaces` | List all interfaces with stats | — |
| `get_interface` | Get interface detail | `{"name": "..."}` |
| `interface_up` | Set interface online | `{"name": "..."}` |
| `interface_down` | Set interface offline | `{"name": "..."}` |
| `reconnect_interface` | Force reconnect | `{"name": "..."}` |
| `teardown_interface` | Force teardown | `{"name": "..."}` |

### 3.3 Interface-Specific
| Opcode | Purpose | Parameters |
|---|---|---|
| `udp_send` | Send UDP packet (test inject) | `{"hex_data": "...", "to": {"ip": "...", "port": N}}` |
| `tcp_server_start` | Start TCP server | `{"port": N, "auto_reply": bool}` |
| `tcp_client_connect` | Initiate TCP client connect | `{"host": "...", "port": N}` |
| `tcp_disconnect` | Force TCP disconnect | `{"interface": "..."}` |
| `tcp_inject_data` | Inject bytes into TCP stream | `{"interface": "...", "hex_data": "..."}` |
| `auto_set_peers` | Set/manipulate AutoInterface peer list | `{"peers": [...]}` |
| `auto_inject_discovery` | Inject fake discovery packet | `{"interface": "...", "from_addr": "...", "hex_token": "..."}` |
| `ax25_decode` | Decode AX.25 frame | `{"hex_frame": "..."}` |
| `ax25_encode` | Encode AX.25 frame | `{"callsign": "...", "ssid": N, "data": "..."}` |
| `kiss_to_hdlc` | KISS→HDLC conversion test | — |
| `hdlc_to_kiss` | HDLC→KISS conversion test | — |

### 3.4 Channel
| Opcode | Purpose | Parameters |
|---|---|---|
| `channel_open` | Open a channel on a link | `{"link_hash": "..."}` |
| `channel_send` | Send message over channel | `{"channel_id": "...", "msgtype": N, "data": {...}}` |
| `channel_recv` | Receive (poll) from channel | `{"channel_id": "..."}` |
| `channel_register_type` | Register message type | `{"channel_id": "...", "msgtype": N}` |
| `channel_add_handler` | Add message handler | `{"channel_id": "..."}` |
| `channel_remove_handler` | Remove message handler | `{"channel_id": "..."}` |
| `channel_close` | Close channel | `{"channel_id": "..."}` |
| `channel_stats` | Get channel window/state | `{"channel_id": "..."}` |

### 3.5 Discovery
| Opcode | Purpose | Parameters |
|---|---|---|
| `discover_start` | Start discovery announcer | — |
| `discover_stop` | Stop discovery announcer | — |
| `discover_list` | List discovered interfaces | `{"only_available": bool}` |
| `discover_autoconnect` | Trigger autoconnect | — |
| `discover_inject_announce` | Inject fake discovery announce | `{"hex_payload": "..."}` |

### 3.6 Transport & Routing
| Opcode | Purpose | Parameters |
|---|---|---|
| `drop_path` | Expire a path | `{"destination_hash": "..."}` |
| `drop_all_via` | Drop paths via transport | `{"transport_hash": "..."}` |
| `drop_announce_queues` | Clear announce queues | — |
| `get_path_table` | Dump path table | `{"max_hops": N}` |
| `get_rate_table` | Dump announce rate table | — |

### 3.7 Blackhole
| Opcode | Purpose | Parameters |
|---|---|---|
| `blackhole_identity` | Add blackhole entry | `{"hash": "...", "until": N, "reason": "..."}` |
| `unblackhole_identity` | Remove blackhole entry | `{"hash": "..."}` |
| `list_blackholed` | List blackholed identities | — |

### 3.8 Profiling & Debug
| Opcode | Purpose | Parameters |
|---|---|---|
| `profiler_start` | Enable Profiler | `{"tag": "..."}` |
| `profiler_stop` | Get Profiler results | `{"tag": "..."}` |

### 3.9 Resolver (stub — for future)
| Opcode | Purpose | Parameters |
|---|---|---|
| `resolve_identity` | Resolve identity name | `{"name": "..."}` (expected to fail/return None) |

---

## 4. Test Cases by Category

### 4.1 Reticulum: Startup & Shutdown

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T01 | **Default config creation** | Start Reticulum without config file | Config created at `~/.reticulum/config`, default [interfaces] with AutoInterface |
| T02 | **Custom configdir** | Start with `configdir=/tmp/test_reticulum` | All paths under /tmp/test_reticulum |
| T03 | **Singleton enforcement** | Create two Reticulum instances | Second raises OSError |
| T04 | **Shared instance: first starts server** | Start Reticulum with share_instance=Yes | LocalServerInterface active on port 37428 |
| T05 | **Shared instance: second connects** | Start second Reticulum in same dir | LocalClientInterface connects to first |
| T06 | **Shared instance: require_shared=True, none available** | Start with require_shared=True | Raises SystemError |
| T07 | **Shared instance: server shutdown, clients notified** | Kill shared instance | Client detects disconnect, attempts reconnect |
| T08 | **Config error: missing required fields** | Config with incomplete interface section | Interface skipped with error, or panic depending on context |
| T09 | **Config error: duplicate interface names** | Two interfaces with same name | RNS.panic() |
| T10 | **Signal handling: SIGINT** | Send SIGINT | `detach_interfaces()` → `exit_handler()` → cleanup |
| T11 | **Signal handling: SIGTERM** | Send SIGTERM | Same as SIGINT |
| T12 | **Log file rotation** | Fill log beyond LOG_MAXSIZE (5MB) | Log rotates to `.1`, new file created |
| T13 | **Log callback mode** | Set callable logdest | Each log line delivered to callback |
| T14 | **Transport mode startup** | `enable_transport = Yes` in config | `transport_enabled()` returns True, networking enabled |
| T15 | **Standalone mode fallback** | Start when shared instance unreachable and no port conflict | `is_standalone_instance = True` |

### 4.2 Reticulum: Config Loading

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T16 | **All config options parsed** | Config with all [reticulum] options | Each __private member set correctly |
| T17 | **Network identity creation** | Config with `network_identity = path` | New identity created if file absent |
| T18 | **Network identity loading** | Config with existing identity file | Identity loaded from file |
| T19 | **Invalid config values** | Set `ic_burst_hold = -1` | Value rejected (v >= 0 check), default retained |
| T20 | **Remote management ACL** | Set `remote_management_allowed` with hashes | Hashes added to Transport.remote_management_allowed |

### 4.3 Interfaces: Base Interface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T21 | **Mode constants** | Create interface with each mode | `interface.mode` matches config |
| T22 | **Optimise MTU: very fast (1 Gbps)** | Set bitrate=1_000_000_000 | HW_MTU=524288 |
| T23 | **Optimise MTU: moderate (500 kbps)** | Set bitrate=500_000 | HW_MTU=1024 |
| T24 | **Optimise MTU: slow (9600 bps)** | Set bitrate=9600 | HW_MTU=None |
| T25 | **Ingress control: burst activate** | Send announces faster than threshold | `ic_burst_active=True`, announces held |
| T26 | **Ingress control: burst release** | After burst hold, wait | Held announces released in priority order |
| T27 | **Ingress control: new interface threshold** | age < IC_NEW_TIME, same frequency | Higher frequency threshold (`ic_burst_freq_new`) used |
| T28 | **Announce queue: rate limiting** | Queue many announces | Processed at `announce_cap` percent of bitrate |
| T29 | **Announce queue: stale expiry** | Queue announce beyond QUEUED_ANNOUNCE_LIFE | Dropped from queue |
| T30 | **Incoming announce frequency tracking** | Receive multiple announces | `incoming_announce_frequency()` returns correct Hz |
| T31 | **Freq deque decay: under AR_MINFREQ_HZ** | Stop receiving for > AR_FREQ_DECAY | Oldest samples popleft'd, frequency drops to 0 |
| T32 | **process_held_announces with empty held_announces** | Call when empty | No-op, no error |
| T33 | **should_ingress_limit with ingress_control=False** | Set ingress_control=False | Always returns False |

### 4.4 Interfaces: UDP Interface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T34 | **UDP: bind + send/receive** | Create UDPInterface on port, send packet to another node | Packet received on other side |
| T35 | **UDP: broadcast send** | Use forward_ip as broadcast | Packet transmitted via SO_BROADCAST |
| T36 | **UDP: device IP resolution** | Specify device name | bind_ip and forward_ip resolved from device |
| T37 | **UDP: port auto-assignment** | Specify only port → used for both bind and forward | bindport=port, forwardport=port |
| T38 | **UDP: sendto failure** | Send to unreachable address | Logs error, no crash |

### 4.5 Interfaces: TCP Client/Server

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T39 | **TCP: server binds and accepts** | Start TCPServerInterface on port | server.serve_forever running, online=True |
| T40 | **TCP: client connects to server** | TCPClientInterface(target_ip, target_port) to TCPServerInterface | Spawned interface appears, online=True |
| T41 | **TCP: client sends data** | process_outgoing on client | Server receives, process_incoming called |
| T42 | **TCP: server sends data** | process_outgoing on spawned | Client receives |
| T43 | **TCP: client disconnect → reconnect** | Close client socket | initiator=True → reconnect() called |
| T44 | **TCP: server disconnect → no reconnect** | Close client socket, non-initiator | teardown() called |
| T45 | **TCP: max reconnect tries reached** | Set max_reconnect_tries=3, prevent connect | After 3 attempts, teardown() called |
| T46 | **TCP: KISS framing** | Enable kiss_framing | Frames wrapped in KISS FEND/CMD_DATA |
| T47 | **TCP: HDLC framing** | Default (no kiss_framing) | Frames wrapped in HDLC FLAG |
| T48 | **TCP: IPv6 support** | TCPServerInterface with IPv6 bind | ThreadingTCP6Server used |
| T49 | **TCP: fixed MTU** | Set fixed_mtu in config | FIXED_MTU=True, AUTOCONFIGURE_MTU=False |
| T50 | **TCP: fixed MTU too small** | fixed_mtu < Reticulum.MTU (500) | Raises ValueError |
| T51 | **TCP: I2P tunnel timeouts** | Set i2p_tunneled=True | Different keepalive parameters applied |
| T52 | **TCP: server dual-stack (device resolution)** | Specify device name | Address resolved via netinfo |
| T53 | **TCP: server accept failure** | Simulate accept error | Logged, no crash |

### 4.6 Interfaces: AutoInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T54 | **Auto: peer discovery via multicast** | Two AutoInterface instances on same network | Peers discovered, AutoInterfacePeer spawned |
| T55 | **Auto: authentication hash check** | Send bad discovery token | Packet ignored, debug log |
| T56 | **Auto: peer timeout** | Stop sending from one side | After PEERING_TIMEOUT, peer removed |
| T57 | **Auto: multicast echo timeout** | Block multicast on interface | Carrier lost detected, carrier_changed=True |
| T58 | **Auto: carrier recovery** | Re-enable multicast | Carrier recovered, carrier_changed=True |
| T59 | **Auto: link-local address change** | Change interface IPv6 address | Adopted interface updated, new UDP server started |
| T60 | **Auto: multi-interface dedup** | Same data arrives on two interfaces | Second copy within MULTI_IF_DEQUE_TTL ignored |
| T61 | **Auto: no suitable interfaces** | Run on interface-less system | Logs warning, `suitable_interfaces == 0` |
| T62 | **Auto: reverse peering** | Peer behind NAT | Unicast peering packet sent |
| T63 | **Auto: group isolation** | Two groups with different group_id | No cross-group peering |
| T64 | **Auto: ignored interfaces** | Set ignored_devices | Skipped during enumeration |
| T65 | **Auto: allowed interfaces** | Set devices whitelist | Only listed interfaces used |

### 4.7 Interfaces: LocalInterface (Shared Instance)

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T66 | **LocalServer: client connects** | Connect to LocalServerInterface | Spawned LocalClientInterface, online=True |
| T67 | **LocalClient: HDLC framing** | Send data through LocalClientInterface | Correct HDLC frame format |
| T68 | **LocalClient: reconnect on disconnect** | Close client socket | reconnecting=True, attempts reconnect |
| T69 | **LocalClient: bitrate simulation** | Set _force_bitrate | Sleep inserted per send to simulate latency |
| T70 | **LocalClient: Android sleep pause** | On Android, detect pause | TX drops during pause timeout |

### 4.8 Interfaces: BackboneInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T71 | **Backbone: server binds and listens** | Start BackboneInterface | epoll listener registered, online=True |
| T72 | **Backbone: client connects** | BackboneClientInterface to server | Client registered in epoll, spawned interface active |
| T73 | **Backbone: Linux-only** | Run on non-Linux | Raises OSError |
| T74 | **Backbone: data transfer via epoll** | Client sends data | Server spawned interface receives via epoll |
| T75 | **Backbone: client disconnect** | Close client socket | epoll HUP → cleanup, receive("") → reconnect/teardown |
| T76 | **Backbone: client EPOLLOUT** | tx_ready() called on interface with pending data | epoll modify to EPOLLOUT, data sent |
| T77 | **Backbone: no bindport configured** | Create BackboneInterface without port | Raises SystemError |
| T78 | **Backbone: invalid fd registration** | Attempt to register fileno=-1 | Logs warning, no crash |

### 4.9 Interfaces: KISS + AX.25

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T79 | **KISS: serial port open** | Open KISSInterface | serial.open(), readLoop started, online=True |
| T80 | **KISS: KISS framing** | Send data | FEND+CMD_DATA+escaped data+FEND |
| T81 | **KISS: flow control** | Enable flow_control | READY command sent, interface_ready gated |
| T82 | **KISS: flow control timeout** | No READY response for 5s | Auto-unlock, warning logged |
| T83 | **KISS: beacon interval** | Set id_interval and id_callsign | Periodic beacon sent |
| T84 | **KISS: preamble/txtail config** | Configure via setPreamble/setTxTail | KISS commands written to serial |
| T85 | **AX.25: header prepend/strip** | Send/receive DataFrame | Correct AX.25 UI header (16 bytes) |
| T86 | **AX.25: invalid callsign** | callsign < 3 or > 6 chars | ValueError |
| T87 | **AX.25: invalid SSID** | SSID outside 0-15 | ValueError |
| T88 | **KISS: no pyserial module** | Remove pyserial | Logs critical, panics |

### 4.10 Interfaces: PipeInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T89 | **Pipe: subprocess spawn** | Create PipeInterface with command | subprocess.Popen executed, pipe_is_open=True |
| T90 | **Pipe: HDLC frame send/receive** | Send data through pipe | HDLC framing on stdin, read from stdout |
| T91 | **Pipe: subprocess termination** | Kill subprocess | readLoop exits, reconnect_pipe starts |
| T92 | **Pipe: respawn delay** | Set respawn_delay | Waits specified seconds before respawn |
| T93 | **Pipe: no command** | Create without command | ValueError |

### 4.11 Interfaces: SerialInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T94 | **Serial: open + configure** | Open SerialInterface | serial open, readLoop started, online=True |
| T95 | **Serial: HDLC framing** | Send data | HDLC framed bytes written to serial |
| T96 | **Serial: read timeout** | Partial frame, 100ms idle | buffer cleared, in_frame=False |

### 4.12 Interfaces: RNodeInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T97 | **RNode: serial detection** | Open RNodeInterface with serial port | Detect command sent, device detected |
| T98 | **RNode: TCP transport** | port="tcp://host:port" | TCP connection established |
| T99 | **RNode: BLE transport** | port="ble://name" or "ble://AA:BB:..." | BLE connection |
| T100 | **RNode: frequency config** | Set frequency | CMD_FREQUENCY sent |
| T101 | **RNode: bandwidth config** | Set bandwidth | CMD_BANDWIDTH sent |
| T102 | **RNode: TX power config** | Set txpower | CMD_TXPOWER sent |
| T103 | **RNode: spreading factor / coding rate** | Set SF and CR | CMD_SF + CMD_CR sent |
| T104 | **RNode: airtime limits** | Set st_alock and lt_alock | CMD_ST_ALOCK + CMD_LT_ALOCK sent |
| T105 | **RNode: firmware version check** | Detect older firmware | firmware_ok=False, may still work |
| T106 | **RNode: invalid frequency range** | freq < 137MHz or > 3GHz | validcfg=False, ValueError |
| T107 | **RNode: invalid TX power** | txpower < 0 or > 37 | validcfg=False, ValueError |
| T108 | **RNode: radio state validation failure** | After init radio state doesn't match | Logs error, serial.close() |

### 4.13 Interfaces: RNodeMultiInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T109 | **RNodeMulti: subinterface creation** | Create with 3 enabled subinterfaces | 3 RNodeSubInterface instances spawned |
| T110 | **RNodeMulti: virtual port selection** | Use CMD_SEL_INT before commands | Correct interface selected |
| T111 | **RNodeMulti: no subinterfaces** | Create with 0 subinterfaces | ValueError |
| T112 | **RNodeMulti: invalid vport reference** | Reference non-existent vport | ValueError |

### 4.14 Interfaces: I2PInterface

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T113 | **I2P: server tunnel** | Create I2PInterface as server | Server tunnel created, b32 address set |
| T114 | **I2P: client tunnel** | I2PInterfacePeer to remote b32 | Client tunnel via SAM |
| T115 | **I2P: tunnel stale detection** | Stop receiving I2P data | Watchdog sets TUNNEL_STATE_STALE |
| T116 | **I2P: keepalive** | No outgoing for I2P_PROBE_AFTER | HDLC flags sent as keepalive |
| T117 | **I2P: tunnel teardown on read timeout** | No data for I2P_READ_TIMEOUT | Socket shutdown, reconnect |

### 4.15 Channel: Multi-Channel Architecture

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T118 | **Channel: open and close** | Open channel via link.get_channel() | Channel instance, context manager cleanup on exit |
| T119 | **Channel: register message type** | Register MessageBase subclass | Message accepted, factory stored |
| T120 | **Channel: register system message type** | Register with MSGTYPE ≥ 0xf000 | ChannelException unless is_system_type=True |
| T121 | **Channel: register invalid (no MSGTYPE)** | Register class with MSGTYPE=None | ChannelException(ME_INVALID_MSG_TYPE) |
| T122 | **Channel: register non-MessageBase** | Register unrelated class | ChannelException(ME_INVALID_MSG_TYPE) |
| T123 | **Channel: send message** | Send registered message type | Envelope packed, sent via outlet, tracked in TX ring |
| T124 | **Channel: receive message** | Inject raw envelope into _receive | Message unpacked, callbacks invoked |
| T125 | **Channel: send when window full** | Fill window with undelivered messages | ChannelException(ME_LINK_NOT_READY) |
| T126 | **Channel: message too big** | Send message > outlet.mdu | ChannelException(ME_TOO_BIG) |
| T127 | **Channel: retry on timeout** | Message times out | Retried with exponential backoff (1.5^x) |
| T128 | **Channel: retry count exceeded** | 5 timeouts on same message | shutdown() + outlet.timed_out() |
| T129 | **Channel: delivery → window growth** | Message delivered | Window incremented by 1 (up to window_max) |
| T130 | **Channel: duplicate sequence** | Receive same envelope twice | Logged as duplicate, second is_new=False → return |
| T131 | **Channel: out-of-order delivery** | Message 2 arrives before message 1 | Held in RX ring until message 1 arrives |
| T132 | **Channel: sequence wrap-around** | Sequence at 65535, next is 0 | Modular arithmetic works, window tracking continues |
| T133 | **Channel: fast rate ramping** | RTT < 0.18s for 10 rounds | window_max increases to WINDOW_MAX_FAST (48) |
| T134 | **Channel: medium rate ramping** | RTT 0.18-0.75s for 10 rounds | window_max increases to WINDOW_MAX_MEDIUM (12) |
| T135 | **Channel: slow link (RTT > 1.45s)** | Create channel with high RTT | window=1, window_max=1, window_min=1 |
| T136 | **Channel: add/remove message handlers** | Add handler returns True → stop propagation | Second handler not called |
| T137 | **Channel: handler exception** | Handler raises Exception | Logged, continues to next handler |
| T138 | **Channel: multiple handlers** | Add multiple handlers | Each called in order until one returns True |

### 4.16 Discovery

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T139 | **Discovery: interface announcer start/stop** | Create InterfaceAnnouncer, start then stop | Thread starts, periodic job runs, stops on should_run=False |
| T140 | **Discovery: announce scheduled for due interface** | Set up discoverable interface past announce interval | Announce sent with correct app_data |
| T141 | **Discovery: stamp generation and caching** | Generate same stamp twice | Cached, recomputation avoided |
| T142 | **Discovery: stamp validation** | Inject announce with valid stamp | accepted_and_processed |
| T143 | **Discovery: stamp validation failure** | Inject announce with bad stamp | "Ignored discovered interface with invalid stamp" |
| T144 | **Discovery: stamp value too low** | Stamp value < required | "Ignored discovered interface with stamp value X" |
| T145 | **Discovery: unauthorized source** | Set discovery_sources, announce from other identity | "Ignored" log |
| T146 | **Discovery: encrypted announce** | Set discovery_encrypt with network_identity | Payload encrypted, receiver decrypts |
| T147 | **Discovery: encrypted without network identity** | Set discovery_encrypt without identity | "no network identity configured, aborting" |
| T148 | **Discovery: interface data persistence** | Receive valid announce | Info written to storage/discovery/interfaces/ |
| T149 | **Discovery: stale data removal** | data older than THRESHOLD_REMOVE | File deleted |
| T150 | **Discovery: corrupt data file** | Write bad msgpack to file | Logged warning, skipped |
| T151 | **Discovery: autoconnect to BackboneInterface** | Receive Backbone announce, autoconnect enabled | BackboneClientInterface created and added |
| T152 | **Discovery: autoconnect monitor** | Connected interface goes offline | Down timer starts, after DETACH_THRESHOLD → detach |
| T153 | **Discovery: bootstrap fallback** | All autoconnect interfaces offline | Bootstrap interfaces re-added |
| T154 | **Discovery: max autoconnect reached** | Online count hits max_autoconnected_interfaces | Bootstrap-only interfaces torn down |

### 4.17 Blackhole

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T155 | **Blackhole: add identity** | blackhole_identity(hash) | Entry appears in blackholed_identities |
| T156 | **Blackhole: invalid hash length** | Hash not 16 bytes | Returns False |
| T157 | **Blackhole: remove identity** | unblackhole_identity(hash) | Entry removed |
| T158 | **Blackhole: updater fetches list** | BlackholeUpdater with source | Link established, /list request made, identities added |

### 4.18 Resolver (Stub)

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T159 | **Resolver: resolve_identity** | Call resolve_identity("anything") | Returns None (no-op) |

### 4.19 Edge Cases: Data Persistence & Caching

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T160 | **Persist: gracious interval check** | DATA_PERSIST just after GRACIOUS_PERSIST_INTERVAL | Triggers persist in background thread |
| T161 | **Cache clean: resource cache** | File older than RESOURCE_CACHE in resourcepath | File deleted |
| T162 | **Cache clean: packet cache** | File older than DESTINATION_TIMEOUT in cachepath | File deleted |
| T163 | **Cache clean: non-hash-length files** | File named not matching hash length | Skipped (no delete) |

### 4.20 Thread Safety & Concurrency

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T164 | **Concurrent: multiple announces on same interface** | 10 threads announce simultaneously | Rate limiting enforced, no data corruption |
| T165 | **Concurrent: process_outgoing while write_lock** | AutoInterface multi-threaded send | Write lock acquired, no interleaving |
| T166 | **Concurrent: Channel send/recv from separate threads** | Thread A sends, Thread B receives | RLock ensures no race |
| T167 | **Concurrent: graceful_persist_lock** | Two persist events simultaneously | Second one blocked by lock |

### 4.21 Protocol: IFAC (Interface Access Control)

| ID | Test Case | Steps | Expected |
|---|---|---|---|
| T168 | **IFAC: network name binding** | Set network_name on interface | ifac_key derived from hashed name |
| T169 | **IFAC: passphrase binding** | Set passphrase | ifac_key derived from hash(name + passphrase) |
| T170 | **IFAC: identity + signature** | Interface with ifac_key | ifac_identity created, ifac_signature generated |

---

## Summary of Findings

**Files analyzed:** 18 source files across `RNS/` core and `RNS/Interfaces/`

**Key architectural observations:**

1. **Singleton Reticulum** with shared-instance IPC via TCP or AF_UNIX sockets — this is the most critical integration path for testiculum, since a test harness likely needs two or more independent Reticulum instances.

2. **Three interface categories:**
   - **Transport interfaces** (UDP, TCP, Auto, Backbone, I2P) — bidirectional networking
   - **Serial interfaces** (Serial, KISS, AX.25KISS, RNode, RNodeMulti) — radio/serial hardware
   - **Local interfaces** (LocalClient, LocalServer) — shared instance IPC

3. **Channel subsystem** is a fully independent reliable-message layer on top of links, with its own sliding window flow control, retry logic, and message registration.

4. **Discovery subsystem** uses PoW stamps (LXMF LXStamper) to prevent spam, and persists discovered interfaces to disk with automatic reconnection.

5. **Ingress/Egress control** operates per-interface with frequency-based burst detection, announce holding, and rate-limited release.

6. **Resolver is a stub** — the `resolve_identity` method is empty (pass).

7. **The `panic()` function** calls `os._exit(255)` directly, bypassing normal Python cleanup — important to test as it may leave stale state.

**Recommended new RTCP opcodes:** 45+ new opcodes needed across 9 categories (Section 3) to fully exercise all behaviors identified in the 170 test cases (Section 4).
