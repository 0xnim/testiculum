# Topology YAML Format

Topology files describe the network layout and node configuration for a
test. They can be loaded with `testiculum.topology.load_topology()`.

## Fields

```yaml
name: "my-topology"           # Human-readable name
network:
  type: udp_pair              # udp_pair | shared_udp | tcp_pair
  ports: [4201, 4202]         # Port assignments
nodes:
  - name: alpha               # Node name
    type: rsticulumd          # rsticulumd | rnsd
    interface: udp            # udp | tcp_server | tcp_client
    bind: "127.0.0.1:4201"    # Listen address
    api_port: 43201           # Required for rsticulumd
    forward: "127.0.0.1:4202" # Outbound forwarding (rnsd only)
```

## Examples

### Two-node UDP with forwarding

```yaml
name: "two-node-udp"
network:
  type: udp_pair
  ports: [4201, 4202]
nodes:
  - name: alice
    type: rnsd
    interface: udp
    bind: "127.0.0.1:4201"
    forward: "127.0.0.1:4202"
  - name: bob
    type: rnsd
    interface: udp
    bind: "127.0.0.1:4202"
    forward: "127.0.0.1:4201"
```

### Two-node TCP

```yaml
name: "two-node-tcp"
network:
  type: tcp_pair
  ports: [4201]
nodes:
  - name: alice
    type: rnsd
    interface: tcp_server
    bind: "127.0.0.1:4201"
  - name: bob
    type: rnsd
    interface: tcp_client
    forward: "127.0.0.1:4201"
```

### Three-node line

```yaml
name: "three-node-line"
network:
  type: line
  ports: [4201, 4202, 4203]
nodes:
  - name: alpha
    type: rnsd
    bind: "127.0.0.1:4201"
    forward: "127.0.0.1:4202"
  - name: beta
    type: rnsd
    bind: "127.0.0.1:4202"
    forward: "127.0.0.1:4201"
  - name: gamma
    type: rnsd
    bind: "127.0.0.1:4203"
    forward: "127.0.0.1:4202"
```

### Heterogeneous (rnsd + rsticulumd)

```yaml
name: "hybrid"
network:
  type: udp_pair
  ports: [4201, 4202]
nodes:
  - name: python_node
    type: rnsd
    bind: "127.0.0.1:4201"
    forward: "127.0.0.1:4202"
  - name: rust_node
    type: rsticulumd
    bind: "127.0.0.1:4202"
    api_port: 43201
```

## Programmatic Construction

Topologies can also be created in Python directly:

```python
from testiculum.topology import Topology, NetworkConfig, NodeConfig

topo = Topology(
    name="my-test",
    network=NetworkConfig(type="udp_pair", ports=[24200, 24201]),
    nodes=[
        NodeConfig(name="alpha", impl="rnsd",
                   bind="127.0.0.1:24200", forward="127.0.0.1:24201"),
        NodeConfig(name="beta", impl="rnsd",
                   bind="127.0.0.1:24201", forward="127.0.0.1:24200"),
    ],
)
```
