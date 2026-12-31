# Metrics

What Dashb can measure. Which of these exist depends on the PC.

## Naming

`<component>[<device>].<quantity>[.<variant>]`, in lower snake case.

- **No units in names.** The unit is in the metadata and is fixed for each name.
- **The plain name is the headline value.** `cpu.temperature` is the one most people
  want; variants add detail, as in `cpu.clock.per_core`.
- **Devices go in brackets:** `gpu[0].temperature`, `disk[PhysicalDrive0].read_rate`.
  Take ids from the matching `*.devices` metric and treat them as opaque text.
- **Without a device,** `disk` and `network` are totals and `gpu` is the primary GPU, as
  chosen by core.

## Values

- Units: `%` (0-100), `bytes`, `bytes/s`, `C`, `W`, `V`, `MHz`, `s`, `count`.
- Every metric can be read once or watched.
- `null` means the metric exists but could not be read just now.
- `per_core` values are arrays. `cpu.utilization.per_core` has one entry per **logical**
  core. The others have one per **physical** core the sensors report. Entries can be
  `null`, and the two lengths often differ.
- `*.devices` values are arrays of `{id, name}`, possibly with more fields.

## List

| Name | Unit |
| --- | --- |
| `cpu.utilization` | % |
| `cpu.utilization.per_core` | % |
| `cpu.temperature` | C |
| `cpu.power` | W |
| `cpu.power.per_core` | W |
| `cpu.voltage` | V |
| `cpu.voltage.per_core` | V |
| `cpu.clock` | MHz |
| `cpu.clock.per_core` | MHz |
| `cpu.clock_effective` | MHz |
| `cpu.clock_effective.per_core` | MHz |
| `cpu.cores.logical` | count |
| `cpu.cores.physical` | count |
| `gpu.utilization` | % |
| `gpu.temperature` | C |
| `gpu.power` | W |
| `gpu.power.limit` | W |
| `gpu.clock` | MHz |
| `gpu.fan_speed` | % |
| `gpu.memory.used` | bytes |
| `gpu.memory.total` | bytes |
| `gpu.memory.clock` | MHz |
| `gpu.devices` | list |
| `memory.used` | bytes |
| `memory.available` | bytes |
| `memory.total` | bytes |
| `memory.utilization` | % |
| `swap.used` | bytes |
| `swap.total` | bytes |
| `swap.utilization` | % |
| `disk.read_rate` | bytes/s |
| `disk.write_rate` | bytes/s |
| `disk.devices` | list |
| `network.receive_rate` | bytes/s |
| `network.send_rate` | bytes/s |
| `network.devices` | list |
| `host.name` | text |
| `host.os` | text |
| `host.uptime` | s |

All `gpu`, `disk` and `network` metrics except `*.devices` also exist per device.
