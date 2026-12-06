# AIOps benchmark

This repository reproduces the incident that the models in the benchmark investigate: a small Kubernetes cluster on KVM, a Java service with a memory defect, the load that makes it fail, and the OpenTelemetry pipeline that ships its metrics, logs and traces to Elastic Cloud, where the models investigate it through the Elastic Agent Builder MCP server.

The benchmark specification and pre-registration live in [`spec.md`](spec.md), methodological decisions in [`docs/decisions.md`](docs/decisions.md), and dated provider pricing screenshots in [`docs/prices/`](docs/prices/).

The results of the official battery live in [`docs/results/official-20261205T173039Z/`](docs/results/official-20261205T173039Z/): the ranking and tables in [`README.md`](docs/results/official-20261205T173039Z/README.md), every answer by model in ranking order in [`ANSWERS.md`](docs/results/official-20261205T173039Z/ANSWERS.md) and [`ANSWERS.pdf`](docs/results/official-20261205T173039Z/ANSWERS.pdf), the full transcripts in [`runs/`](docs/results/official-20261205T173039Z/runs/), the frozen blind grades and the unblinding key in [`grading/scores.csv`](docs/results/official-20261205T173039Z/grading/scores.csv) and [`grading/key.json`](docs/results/official-20261205T173039Z/grading/key.json), and the Elastic agent run in [`docs/results/elastic-agent/`](docs/results/elastic-agent/).

## Quick start

> **Security note.** The lab is built to fail, and it must never be exposed to the internet. Keep the lab on its own NAT network, as `lab-vms.sh` builds it, and do not forward any port to it. Do not change `airline_api_image` once a battery has been calibrated against it, because a new image changes the incident.

On a Debian 13 host with KVM, about 24 GiB of free memory and 180 GiB of free disk:

1. Install the tools. The distribution packages:

   ```
   sudo apt install qemu-system-x86 libvirt-daemon-system libvirt-clients virtinst \
     curl openssl openssh-client iproute2 iputils-ping ansible
   ```

   and, from their own projects, `kubectl` 1.37, Helm 4 and Docker or Podman; [Requirements](#requirements) shows one way to install each. The background traffic needs Docker; the incident load and the harness run on Docker or Podman.

2. Get the code:

   ```
   git clone https://github.com/geslima/AIOps-benchmark.git
   cd AIOps-benchmark
   ```

3. In Elastic Cloud, create a Serverless Observability project (Complete tier), note its managed OTLP endpoint with port (for example `https://my-project.ingest.us-east-1.aws.elastic.cloud:443`, `:443` is added automatically if omitted) under **Elastic Cloud, your project, Manage, Application endpoints, OpenTelemetry**, and create an ingest API key. Without them the lab still builds, but nothing is exported to Elastic.

4. Build the lab:

   ```
   ./lab.sh up
   ```

   It asks for your `sudo` password, a password for your user on the VMs, and the Elastic managed OTLP endpoint and ingest API key, all in the first minute, and then works on its own for a little over half an hour.

5. Check it:

   ```
   export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
   kubectl get nodes
   curl -s http://10.77.0.200/api/airports/JFK; echo
   ```

   Expect three nodes `Ready` and one airport in JSON.

6. Start the background traffic, an ordinary day of requests that runs until you stop it, and leave it for exactly 2 hours:

   ```
   ./load/background.sh start
   ```

7. Cause the incident:

   ```
   HEALTHY_RATE=0 DECOY_PER_MINUTE=0 ./load/run.sh
   ```

   It adds only the occupancy reports to the background traffic, for a little over 40 minutes. After a warm-up of small reports, the seven-day reports trigger `OOMKilled` restarts (3 in the smoke-test calibration, at 21, 29 and 37 minutes into the load; see [section 2.2 of the specification](spec.md#22-planted-defect-calibration-and-incident-isolation)): `kubectl -n airline get pods` shows the restarts, and `load/results/<start time>/window.txt` holds the window of the load in UTC, from which the battery's window is worked out (see [Reproducing the benchmark](#reproducing-the-benchmark)). Leave the background traffic running afterwards, as a real service would go on serving.

8. To move from a smoke-test project to the official Elastic project, rebuild the lab from scratch (`./lab.sh down`, delete `ansible/elastic-settings.yml`, then `./lab.sh up` with the official project's OTLP endpoint and ingest key) so that no log, event or restart from the smoke test reaches the official project, then repeat steps 6 and 7 and wait 15 minutes for ingestion to settle. When you have finished:

   ```
   ./load/background.sh stop
   ./lab.sh down
   ```

   > **Warning:** `./lab.sh down` does not stop the k6 load. Stop the background traffic with `./load/background.sh stop` before running it: the `airline-background` container runs with `--restart unless-stopped` and a 24-hour k6 duration, so if it is not stopped it keeps running and comes back after a reboot. `load/run.sh` may also leave its k6 container running if interrupted with Ctrl+C; check with `docker ps` and remove any k6 container left. After `./lab.sh down`, `docker ps | grep k6` should list nothing.

The rest of this guide explains every step in detail. [Troubleshooting](#troubleshooting) covers what can go wrong.

## Reproducing the benchmark

These are the steps to rebuild the incident from nothing and put models to work on it, with what each step should show. The rest of this guide explains each of them in detail.

1. **Smoke test and calibration on a freshly built lab** outside the official Elastic project: run `./lab.sh up` with the smoke-test project's OTLP endpoint and ingest key, verify three nodes `Ready` and one airport in JSON from `curl -s http://10.77.0.200/api/airports/JFK`, run `ansible-playbook site.yml -K` a second time (expect `changed=0` for every host), run exactly 2 hours of background traffic (`./load/background.sh start`), and run calibration as the first incident on that lab (`HEALTHY_RATE=0 DECOY_PER_MINUTE=0 ./load/run.sh`).

2. **Rebuild the lab from scratch for the official project** (`./lab.sh down`, delete `ansible/elastic-settings.yml`, and run `./lab.sh up` with the official project's OTLP endpoint and ingest key). A fresh lab guarantees that no log, event or restart from the smoke test reaches the official project. Run the playbook a second time to verify idempotence:

   ```
   cd ansible
   ansible-playbook site.yml -K
   cd ..
   ```

   The recap should show `changed=0` for every host: the lab is exactly as the playbooks describe it.

3. **Start the background traffic** and leave it for exactly 2 hours before the incident:

   ```
   ./load/background.sh start
   ./load/background.sh status
   ```

   `status` shows the `airline-background` container running. Without the reports, the application's memory does not reach its limit, so `kubectl -n airline get pods` should still show no restarts when you come back.

4. **Cause the incident** on this freshly built lab whose application has served no reports since it started:

   ```
   HEALTHY_RATE=0 DECOY_PER_MINUTE=0 ./load/run.sh
   ```

   Do not restart the application before the load: the restart stays in the cluster's history, and the models treat it as a change. To cause the incident a second time, rebuild the lab from scratch. The run sends only the occupancy reports for JFK, on top of the background traffic, for a little over 40 minutes. Expect the pod to be killed with `OOMKilled` during seven-day reports (from 2024-07-29 to 2024-08-04; 3 kills, at 21, 29 and 37 minutes into the load, in both the smoke-test calibration and the official incident), while smaller reports answer `200`. `kubectl -n airline get pods` then shows the restarts. Leave the background traffic running afterwards.

5. **Work out the window** for the battery from `load/results/<UTC start time>/window.txt`, which holds the start and the end of the load. The battery's window starts after the warm-up of small one- and two-day reports (the cut-off is after the tenth and last warm-up report, about 19 to 20 minutes after the load starts) and ends at `finished`, so that the models do not see the reports' traffic begin at the same moment as the window. Wait 15 minutes after the load finishes so that ingestion in Elastic settles completely before running any model. If the lab host restarts at any point between the start of `./lab.sh up` and the end of this 15-minute settling period, discard the official Elastic project and restart the sequence in a new project.

6. **Prepare the harness** as in [The benchmark harness](#the-benchmark-harness): fill in `harness/.env` with your provider API keys, the Kibana Agent Builder MCP URL (`MCP_URL`) and a read-only API key scoped to the lab's indices and data streams (`MCP_API_KEY`). Audit the MCP tools offered by the server and check each model:

   ```
   ./harness/run.sh mcp
   ./harness/run.sh check <model>
   ```

   Every step should pass, and the summary prints how many tools the MCP server offered. Freeze the permitted read-only, non-LLM tools in `mcp_tools` inside the battery file.

7. **Run a battery.** Update `[window]` and `mcp_tools` in `harness/batteries/dry-run.toml` or `harness/batteries/official.toml` (or a copy under a new name):

   ```
   ./harness/run.sh run dry-run --plan
   ./harness/run.sh run official --plan
   ./harness/run.sh run official
   ```

   `--plan` prints the interleaved order of the runs and the user prompt with your window in it. The results go into `harness/results/<battery>-<UTC time>/`, from which `blind`, `report` and `publish` prepare blind grading, summary tables, `ranking.svg` and sanitised public files. Do not run Elastic's own agents before or during the battery; the 3 out-of-ranking reference runs of Elastic Agent Builder's default agent happen only after the battery finishes, in the same project and over the same window. In the official battery only one completed, because the trial's model quota stopped the second (see [`docs/decisions.md`](docs/decisions.md)).

The models themselves can change: a provider may update a model behind the same id, change its prices or withdraw it, so check each one before you run a battery. Models released after the results are published are not comparable with them, because the results, and this repository, may be part of what they were trained on.

## Two design choices

**No source code, on purpose.** The models tested by the harness never see the code of the service or of this repository. They have what an on-call engineer has at two in the morning: metrics, logs and traces, read through Elastic's MCP server, and nothing else. There are two reasons. The benchmark measures investigation through telemetry alone, and this repository explains the defect in plain words, so handing it over would hand over the answer. Access to the code would likely help, so read the results as what a model can do without it. For the same reason, keep your repository private while a battery runs and do not give the models you test any access to it.

**One situation, so anyone can rebuild it.** The benchmark tests one incident: one service, one failure, one hop from symptom to cause, in a small lab. That is a trade. A benchmark built on many incidents says more about breadth; this one says less, but every part of it is code: one command builds the lab, the load is deterministic, and anyone can rebuild the incident and check the numbers. One scenario is not a contrived one, though. A Java service lifted and shifted from a virtual machine into Kubernetes, still carrying the `-Xmx` it was given years ago, into a container with half that memory, is sadly common, and so is a report written for a big server that now runs in a small pod. A model that scores three out of three here has not been shown to be ready for on-call. A model that scores none missed a simple, single-hop case, and a familiar one.

## How it is put together

The cluster has three Debian 13 virtual machines on a single KVM host, with Kubernetes 1.37 installed by kubeadm.

The repository is meant to be read as well as run. Every choice that affects the experiment (disk caching, swap, time zone, network ranges, kube-proxy mode) is set explicitly and explained below.

| VM | Role | vCPU | Memory | Disks |
|---|---|---|---|---|
| k8s-cp | control plane | 2 | 4 GiB | 30 GiB |
| k8s-db | worker (PostgreSQL only) | 4 | 12 GiB | 30 GiB + 80 GiB data disk |
| k8s-app | worker | 4 | 8 GiB | 40 GiB |

The work is split into steps:

1. `lab-vms.sh` creates a dedicated network and the VMs, and writes the Ansible inventory.
2. `ansible/site.yml` updates the VMs, installs Kubernetes and then the cluster add-ons, each with its values file in `addons/`: the Calico network plugin, the MetalLB load balancer, metrics-server, the Envoy Gateway entry point and a local volume for PostgreSQL. It ends by installing PostgreSQL, restoring the postgres_air database with the indexes its authors publish, and creating a read-only database user for the application. It then installs the OpenTelemetry operator with the Elastic Distribution of OpenTelemetry (EDOT), which collects the cluster's telemetry, and a collector for PostgreSQL's own metrics. Last, it installs the application, `airline-api`, from an image that GitHub Actions builds out of `app/`.

Each step is one command, and `lab.sh up` runs both in one go (see [One command](#one-command)). Later changes can be applied with `ansible/addons.yml`, which touches only the add-ons, `ansible/database.yml`, which touches only PostgreSQL and the application's database user, `ansible/telemetry.yml`, which touches only the host collectors, the OpenTelemetry operator and the PostgreSQL metrics collector, or `ansible/application.yml`, which touches only the application.

## Requirements

- A Linux host with KVM. `lab-vms.sh` has only been tested on **Debian 13**; it warns and carries on elsewhere.
- About 24 GiB of free memory and 180 GiB of free disk in the libvirt pool (`/var/lib/libvirt/images` by default), plus 1.4 GB in the repository folder for the database dump.
- A free /24 IPv4 range for the lab network, `10.77.0.0/24` by default. The script checks that the host cannot already reach it.
- `kubectl` 1.36, 1.37 or 1.38 on the host, to manage the cluster. The Kubernetes [version skew policy](https://kubernetes.io/releases/version-skew-policy/) supports a client one minor version older or newer than the cluster (1.37). Install it however you prefer; the [official instructions](https://kubernetes.io/docs/tasks/tools/) cover the usual options.
- [Helm](https://helm.sh/docs/intro/install/) 4 on the host, for the cluster add-ons. Helm 3 gets no further minor releases.
- [Docker](https://docs.docker.com/engine/install/debian/) or Podman on the host, only to generate load with k6 (see [Generating load](#generating-load)), to run the [benchmark harness](#the-benchmark-harness) and to try or rebuild the application image. The background traffic (`load/background.sh`) needs Docker; the incident load (`load/run.sh`) and the harness run on Docker or Podman. The lab itself does not need either.

The playbook checks `kubectl` and Helm before it touches any VM, and stops with a clear message if one is missing or out of range.

On Debian 13, the distribution packages for both steps:

```
sudo apt install qemu-system-x86 libvirt-daemon-system libvirt-clients virtinst \
  curl openssl openssh-client iproute2 iputils-ping ansible
```

<details>
<summary>One way to install kubectl on Debian 13</summary>

Debian does not package `kubectl`. This adds the official Kubernetes repository for the 1.37 channel:

```
sudo install -d -m 755 /etc/apt/keyrings
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.37/deb/Release.key \
  | sudo tee /etc/apt/keyrings/kubernetes.asc >/dev/null
printf 'Types: deb\nURIs: https://pkgs.k8s.io/core:/stable:/v1.37/deb/\nSuites: /\nSigned-By: /etc/apt/keyrings/kubernetes.asc\n' \
  | sudo tee /etc/apt/sources.list.d/kubernetes.sources >/dev/null
sudo apt update
sudo apt install kubectl
```

</details>

<details>
<summary>One way to install Helm on Debian 13</summary>

Debian does not package Helm either. This downloads the official binary and checks it against the published checksum before installing it:

```
cd /tmp
VER=v4.3.1
curl -fsSLO https://get.helm.sh/helm-$VER-linux-amd64.tar.gz
curl -fsSLO https://get.helm.sh/helm-$VER-linux-amd64.tar.gz.sha256sum
sha256sum -c helm-$VER-linux-amd64.tar.gz.sha256sum
tar -xzf helm-$VER-linux-amd64.tar.gz
sudo install -m 755 linux-amd64/helm /usr/local/bin/helm
helm version
```

`sha256sum -c` must print `OK` before you install the binary.

</details>

## Getting the code

Keep the repository in a directory of its own and run every command in this guide from its root:

```
git clone https://github.com/geslima/AIOps-benchmark.git
cd AIOps-benchmark
```

The scripts write files next to themselves (the inventory, the kubeconfig, the install logs), so the directory should not be shared with anything else.

## One command

```
./lab.sh up
```

Run it as your own user, without `sudo`. It asks every question in the first minute and then builds the whole lab on its own, which takes a little over half an hour:

1. your password on this machine, because `lab-vms.sh` needs `sudo`;
2. the password for your user on the VMs, twice;
3. the Elastic managed OTLP endpoint and ingest API key, both optional (see [Host telemetry collector](#host-telemetry-collector)); the endpoint is asked only the first time.

It then runs `lab-vms.sh create` and `ansible-playbook site.yml`, the two steps described below. The VM password and the Elastic API key stay in the script's memory: the password reaches `lab-vms.sh` and Ansible through pipes and the API key reaches Ansible through its environment, never a file or a command line, and are forgotten when the script ends.

`./lab.sh down` deletes everything again, like `sudo ./lab-vms.sh destroy`.

The two steps can still be run one by one, as below, which is the way to follow what each one does.

## Step 1: create the network and the VMs

```
sudo ./lab-vms.sh create
```

The script:

- creates a libvirt NAT network for the lab, `k8s-lab`, unless it already exists (see [The lab network](#the-lab-network));
- downloads the Debian 13 netinst ISO and checks it against Debian's official `SHA256SUMS`; if the download fails, it explains how to find a working link on debian.org and asks for one;
- uses your SSH key (`~/.ssh/id_ed25519`, `id_ecdsa` or `id_rsa`), or creates an ed25519 key if you have none;
- asks for a password for your user on the VMs, used for `sudo` and the serial console only;
- gives the VMs the addresses `.11`, `.12` and `.13` in that network, after checking that nothing else is using them;
- installs the three VMs in parallel without any prompts, using a Debian preseed file;
- writes `ansible/inventory.ini` with the addresses it reserved;
- reads each VM's SSH host key through the QEMU guest agent, a virtio channel between the host and the VM that does not go over the network, and adds it to your `~/.ssh/known_hosts`. Your first SSH connection, and Ansible's, can then check each VM's identity without asking you to trust it blindly.

The installation takes a few minutes. To watch a VM being installed:

```
sudo virsh console k8s-db
```

When it finishes, the script prints the fingerprint of each host key it recorded and the SSH command for each VM. If the guest agent of a VM does not answer, the script says so and that VM's first SSH connection asks you to confirm its key as usual.

### The lab network

The VMs get a network of their own instead of libvirt's `default` network, so that every address has a known purpose and nothing else on the host hands them out:

| Addresses | Used for |
|---|---|
| `10.77.0.1` | the host (gateway and DNS for the VMs) |
| `10.77.0.11`–`.13` | the three VMs, reserved by MAC address |
| `10.77.0.100`–`.199` | DHCP for anything else attached to the network |
| `10.77.0.200`–`.220` | load balancer addresses for the cluster, handed out by MetalLB |

The load balancer range is outside the DHCP range on purpose: on libvirt's `default` network DHCP covers `.2`–`.254`, so it could give a load balancer address to another machine. The script writes the network prefix and the load balancer range into `ansible/inventory.ini`, where the add-ons playbook reads them.

The network uses NAT, like `default`: the VMs reach the internet through the host, and the host reaches the VMs directly.

### What the VMs look like

- Disks on virtio with `cache=none`, `io=native` and `discard=unmap`, so that disk latency inside the VMs reflects the real disk rather than the host page cache.
- CPU model `host-passthrough`.
- One ext4 partition, **no swap**. Swap would change how the cluster behaves when a container hits its memory limit, which is part of the experiment.
- SSH by key only; password login and root login over SSH are disabled.
- Time zone `Europe/London`, locale `en_GB.UTF-8`, clock kept in sync by chrony.
- The three nodes listed in each VM's `/etc/hosts`.
- `k8s-db` has a second disk (`vdb`) for the PostgreSQL data, with the serial number `lab-data` so that step 2 can find it by a stable name (`/dev/disk/by-id/virtio-lab-data`) rather than by the order in which the kernel detects disks. Step 2 formats it.
- The VMs start with the host (libvirt autostart), so the lab comes back on its own after the host restarts: Kubernetes, PostgreSQL and the collectors are all enabled at boot and are ready again a minute or two later.

> **Time zone note.** London is on GMT (equal to UTC) in winter and on BST (UTC+1) from late March to late October. Telemetry timestamps are not affected, but if you compare node logs (`journalctl`) with an incident window written in UTC during summer time, the node logs will read one hour ahead.

### Checking the VMs

Disk settings, from the host:

```
for vm in k8s-cp k8s-db k8s-app; do
  echo "== $vm"
  sudo virsh dumpxml $vm | grep -E "driver name='qemu' type='qcow2'|target dev='vd"
done
```

Each disk should show `cache='none' io='native'` and `bus='virtio'`.

Inside each VM:

```
for ip in $(awk -F'ansible_host=' '/ansible_host=/ {print $2}' ansible/inventory.ini); do
  echo "===== $ip"
  ssh $USER@$ip '
    hostname
    lsblk -d -o NAME,SIZE,SERIAL
    tail -n +2 /proc/swaps | wc -l
    timedatectl | grep -E "Time zone|synchronized"
  '
done
```

Expect the right host name, only `vda` (plus `vdb` with the serial `lab-data` on `k8s-db`), `0` swap devices, and a synchronised clock.

### Other commands

```
sudo ./lab-vms.sh status      # state, role and address of each VM
sudo ./lab-vms.sh inventory   # write ansible/inventory.ini and record the SSH host keys again
sudo ./lab-vms.sh destroy     # delete the VMs, their disks, the inventory, the cluster's credentials and the lab network
```

`destroy` also deletes the files in `ansible/artifacts/` that belong to the deleted cluster: the kubeconfig and the two database passwords (see [Generated files](#generated-files)). Left behind, the kubeconfig would point at a cluster that no longer exists, and `kubectl` would wait for a timeout instead of failing at once. `destroy` removes the `k8s-lab` network only when no other VM uses it, and leaves the Debian ISO in the pool so the next `create` can reuse it.

### Settings you can override

Pass them as environment variables, for example `sudo NEW_NETWORK_PREFIX=10.78.0 ./lab-vms.sh create`.

| Variable | Default | Purpose |
|---|---|---|
| `NETWORK` | `k8s-lab` | libvirt network for the VMs; created if it does not exist |
| `NEW_NETWORK_PREFIX` | `10.77.0` | first three octets of the network the script creates |
| `BRIDGE_NAME` | `virbr-k8slab` | host bridge of the network the script creates |
| `NET_PREFIX` | read from the network | first three octets of the VM addresses on an existing network that is not a /24 |
| `POOL_DIR` | `/var/lib/libvirt/images` | where disks and the ISO are stored |
| `DEBIAN_VERSION` | `13.7.0` | Debian point release to install |
| `ISO_URL` | | a specific netinst ISO link |
| `OSINFO` | `debian13` | libvirt OS id; use `linux2024` if your host does not know Debian 13 |
| `VM_USER` | your user | user created on the VMs |
| `SSH_PUBKEY` | first key found | public key installed on the VMs |
| `KEYMAP` | `br` | console keyboard layout |
| `TIMEZONE` | `Europe/London` | VM time zone |

## Step 2: install Kubernetes and the add-ons with Ansible

```
cd ansible
ansible all -m ping
ansible-playbook site.yml --syntax-check
ansible-playbook site.yml -K
```

`ansible all -m ping` checks that Ansible can reach the three VMs with the generated inventory; each should answer `"ping": "pong"`. `-K` asks for the `sudo` password you chose in step 1; it is used on the VMs only. The playbook first checks `kubectl` and `helm` on this machine, then builds the cluster, then installs the add-ons (see [The cluster add-ons](#the-cluster-add-ons)).

If you created the VMs another way, copy `inventory.example.ini` to `inventory.ini` and edit the addresses.

### What the playbook does

On every node (`common` role):

- checks that the host uses cgroup v2 and that no swap is active;
- upgrades all packages and reboots if the upgrade asks for it;
- loads `overlay` and `br_netfilter` and sets the bridge and forwarding sysctls;
- installs containerd, runc and the CNI plugins from their official release binaries, verifying each download against its published checksum (Debian 13 packages containerd 1.7, and Kubernetes 1.37 needs 2.x); the CNI plugins are unpacked only once per version, because Calico later replaces some of them in `/opt/cni/bin` with its own builds and later runs must not overwrite those;
- sets containerd to the systemd cgroup driver and to the same pause image kubeadm uses, and stops if either setting cannot be confirmed;
- installs kubelet, kubeadm and kubectl from `pkgs.k8s.io` (v1.37 channel) and holds them at that version.

On the control plane (`control_plane` role):

- writes and validates a kubeadm configuration (v1beta4), then runs `kubeadm init`;
- gives your user a kubeconfig on `k8s-cp` and copies it to `ansible/artifacts/kubeconfig` on the host (mode 600, ignored by git).

On `k8s-db` (`data_disks` role), the data disk is prepared for PostgreSQL; see [Local storage for PostgreSQL](#local-storage-for-postgresql).

On every node (`host_collector` role), an OpenTelemetry Collector starts reporting the health of the VM; see [Host telemetry collector](#host-telemetry-collector).

Then:

- the workers join the cluster one at a time (`workers` role);
- the kubelet serving certificates are approved, but only for nodes in the inventory and only when the request asks for that node's own IP address (`serving_certs` role);
- `k8s-db` gets the label `lab/role=db` and the taint `lab/role=db:NoSchedule`, and `k8s-app` gets `lab/role=app` (`node_config` role).

Running `site.yml` again on a working cluster changes nothing: every task reports `ok` or `skipping`.

The kubeadm init output is kept on `k8s-cp` in `/var/log/kubeadm-init.log`.

### Cluster settings

All of them live in `ansible/group_vars/all.yml`.

| Setting | Value | Why |
|---|---|---|
| Kubernetes | 1.37.2 (packages `1.37.2-1.1`) | pinned in `kubernetes_package_version` so every rebuild installs the same patch; set it to `""` to take the latest 1.37 patch instead |
| containerd | 2.3.6 | 2.3 is a long-term support branch and supports Kubernetes 1.37 |
| runc / CNI plugins | 1.5.2 / 1.9.1 | |
| Pod network | `10.244.0.0/16` | Calico's default (`192.168.0.0/16`) would overlap the VM network |
| Service network | `10.96.0.0/12` | kubeadm default |
| kube-proxy mode | `iptables`, set explicitly | the mode kubeadm 1.37 itself writes; works with any CNI |
| API endpoint | control plane IP, port 6443 | the host does not resolve the VM names |
| Reserved resources | 200m CPU and 512Mi for the system, the same for Kubernetes | |
| Eviction | when less than 300Mi of memory is available | |
| Kubelet serving certificates | signed by the cluster (`serverTLSBootstrap: true`) | clients such as metrics-server can verify the kubelet's TLS certificate |

### Host telemetry collector

Every VM runs an OpenTelemetry Collector as a systemd service (`host_collector` role): `otelcol-contrib` 0.164.0, from the project's official Debian package, verified against a pinned checksum. It reports the health of the VM itself, independently of Kubernetes, so a node whose kubelet has stopped still reports.

| Data | Source | Details |
|---|---|---|
| Host metrics, every 15 seconds | `hostmetrics` receiver | CPU time and utilisation per state (user, system, iowait, steal), memory and paging, load average, process counts, disk I/O for each virtual disk (`vda`, and `vdb` on `k8s-db`), use of `/` and of the data disk, traffic on the VM's network interface |
| Kernel messages | `journald` receiver, kernel only | includes the kernel OOM killer, which names the process it killed and how much memory it held |
| kubelet and containerd logs | `journald` receiver, those two units | container restarts, evictions and image pulls, as the node sees them |

Every record carries `host.name`, `k8s.node.name` and `k8s.cluster.name`, so host data can be matched with the Kubernetes data of the same node.

The first run of `site.yml` asks where to send the data, right at the start, after the `sudo` password and before any VM is touched, so the rest of the run needs nobody at the keyboard. The answers are optional: leave them empty and the collectors only count what they would send, writing the counts to their own journal, which is enough to check that collection works.

| Question | Where to find the answer | Kept |
|---|---|---|
| Elastic managed OTLP endpoint | Elastic Cloud, your project, Manage, Application endpoints, OpenTelemetry: the managed OTLP endpoint of the project with port (for example `https://my-project.ingest.us-east-1.aws.elastic.cloud:443`; `:443` is appended automatically if omitted) | on this machine, in `ansible/elastic-settings.yml` (out of git), because it is not secret |
| Elastic ingest API key | Elastic Cloud: an API key with ingestion privileges for the project | **only on the VMs** and in the cluster secret that runs on them, never on this machine |

The API key is typed without being shown and is never written on the host: not in the repository folder, not in a log. On each VM it is kept in `/etc/otelcol-contrib/otelcol-contrib.conf`, readable only by root and the collector, and passed to the collector as an environment variable; it never appears in the configuration file. The `otel_operator` role reads it from there too and keeps it in the cluster, in the `elastic-secret-otel` secret (see [Telemetry with Elastic Cloud](#telemetry-with-elastic-cloud)). It has to stay in both places while the lab runs, because the collectors send data all the time, and it goes away with the VMs when you run `lab-vms.sh destroy`. A dedicated ingest-only key for the lab limits the damage if it leaks, and can be revoked on its own.

Later runs ask nothing: they read the endpoint from `ansible/elastic-settings.yml` and find the key already on the VMs. After `lab-vms.sh destroy` and `create`, the new VMs have no key, so the next run asks for it once. To rotate the key or retarget an existing non-official lab, delete `ansible/elastic-settings.yml` and run `ansible-playbook telemetry.yml -K -e elastic_ask_key=true`, which updates all three VMs, replaces the cluster secret and restarts the collectors. For the official benchmark project after a smoke test, rebuild the lab from scratch (`./lab.sh down`, delete `ansible/elastic-settings.yml`, `./lab.sh up`) instead.

Other choices:

| Setting | Value | Why |
|---|---|---|
| User | `otelcol-contrib`, with `systemd-journal` as an extra group | reads the journal without running as root |
| Memory | collector limit 200 MiB, systemd `MemoryMax=256M` | the collector cannot take memory from the node; it fits in the memory reserved for the system |
| Journal position | kept in `/var/lib/otelcol-contrib` | a restart neither repeats nor skips log lines |
| Network | no receiver listens on the network; health check on `127.0.0.1:13134` and internal metrics on `127.0.0.1:18888` only | stays off default OpenTelemetry Collector ports (`8888`, `13133`) so the `hostNetwork` EDOT node collector can bind them without conflict |
| Configuration | validated with `otelcol-contrib validate` before every restart | a broken configuration stops the playbook instead of the collector |

To check it on a VM:

```
ssh -t $USER@10.77.0.12 'systemctl is-active otelcol-contrib; curl -s 127.0.0.1:13134; echo; sudo journalctl -u otelcol-contrib --since -1min --no-pager | tail -n 4'
```

Expect `active`, a health status of `Server available`, and, without Elastic settings, recent `Metrics` and `Logs` lines from the `debug` exporter that count what would have been sent. `sudo` is needed because only root and the `adm` and `systemd-journal` groups can read the logs of system services.

### Result

```
export KUBECONFIG=$PWD/artifacts/kubeconfig
kubectl get nodes -o wide
```

The three nodes are **Ready**: the playbook only finishes after the network plugin is running and every node has reported Ready.

## The cluster add-ons

`site.yml` ends by running `addons.yml`. You can also run it on its own, for example after editing a values file:

```
cd ansible
ansible-playbook addons.yml
```

It runs on the host, not on the VMs, and needs no `sudo`. It drives the `helm` and `kubectl` you installed, using the kubeconfig from step 2. For each add-on it:

- applies its custom resource definitions only when `kubectl diff` shows they differ from the cluster;
- applies any other cluster-wide objects that come with them only when they are missing or the add-on version changes, because the add-on's own operator may manage them afterwards;
- runs `helm upgrade --install` only when the release is missing, failed, or installed with a different chart version or different values, so running the playbook again does not create needless Helm revisions; every release uses client-side apply (`--server-side=false`), for the reason given under Calico;
- waits until the add-on reports itself ready before moving on.

Versions live in `ansible/group_vars/all.yml` and settings in `addons/<add-on>/values.yaml`. To change a setting, edit the values file and run `addons.yml` again. Running it with nothing changed reports `changed=0`.

To check the cluster from the host afterwards, from the repository root:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
kubectl get nodes
```

### Calico (network plugin)

Calico gives every pod an address and connects pods across nodes. Until it runs, the nodes stay NotReady; after it, they are **Ready**.

The settings in `addons/calico/values.yaml`:

| Setting | Value | Why |
|---|---|---|
| Calico | 3.33.0 | the first release tested with Kubernetes 1.37 |
| IP pool | `10.244.0.0/16`, blocks of /26 | matches the pod network given to kubeadm |
| Encapsulation | VXLAN, with BGP disabled | no BGP daemon to run; on three nodes in one network the overhead is negligible |
| Dataplane | iptables | matches kube-proxy |
| Node address | the node's Kubernetes `InternalIP` | uses the address kubelet already reports instead of guessing from interfaces |
| Calico API server, Goldmane, Whisker | disabled | the Calico resources come as CRDs, and Calico's own flow logs and UI would add pods and logs unrelated to the experiment |
| Tigera operator, Typha, kube-controllers | never on a node labelled `lab/role=db` | `k8s-db` is reserved for PostgreSQL; these components tolerate every taint, so the taint alone does not keep them off |

Calico's CRD chart also ships admission policies (`MutatingAdmissionPolicy` and its binding). After installation the Tigera operator keeps their `mutations` up to date, so it owns that field; re-applying the chart on every run would conflict with it. The playbook therefore applies the CRDs whenever they differ, but the admission policies only when they are missing or the Calico version changes.

The Tigera operator is installed with `--server-side=false`, so Helm uses client-side apply for this release. Helm 4 uses server-side apply by default, which records an owner for every field. The operator writes defaults into the `Installation` resource it manages, so it becomes the owner of fields such as the IP pools, and a later `helm upgrade` would stop with a conflict on `.spec.calicoNetwork.ipPools`. Client-side apply only sends what changed between chart revisions, so it never touches those fields.

<details>
<summary>The same installation by hand</summary>

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig

helm repo add projectcalico https://docs.tigera.io/calico/charts
helm repo update

helm template calico-crds projectcalico/projectcalico.org.v3 --version v3.33.0 \
  --api-versions admissionregistration.k8s.io/v1/MutatingAdmissionPolicy \
  | kubectl apply --server-side -f -

helm upgrade --install calico projectcalico/tigera-operator --version v3.33.0 \
  --namespace tigera-operator --create-namespace \
  --server-side=false \
  -f addons/calico/values.yaml

kubectl get tigerastatus
kubectl get nodes
```

The first command after `helm repo update` installs Calico's custom resource definitions, which version 3.33 ships as a separate chart; the `--api-versions` value is the one Calico documents for Kubernetes 1.36 and later. The next installs the Tigera operator, which then deploys Calico into the `calico-system` namespace. Wait until every line of `kubectl get tigerastatus` reports `AVAILABLE True`.

</details>

`calico-node` still runs on every node, including `k8s-db`, as a network plugin must. To see what runs on the database node:

```
kubectl get pods -A -o wide --field-selector spec.nodeName=k8s-db
```

Expect only `calico-node` and `kube-proxy` (and, once telemetry is installed, its node collector).

### MetalLB (load balancer)

MetalLB gives Services of type `LoadBalancer` an address on the lab network, so the host, where the load generator runs, reaches the cluster's entry point at a fixed address instead of a node port.

The settings in `addons/metallb/values.yaml` and `addons/metallb/address-pool.yaml.j2`:

| Setting | Value | Why |
|---|---|---|
| MetalLB | 0.16.1 | the current release |
| Mode | layer 2, native speaker; FRR and FRR-K8s disabled | layer 2 needs no BGP router, and turning the BGP back ends off removes their pods |
| Address pool | `10.77.0.200`–`.220`, read from `metallb_address_range` in the inventory | outside the network's DHCP range, so no other machine can be given one of these addresses |
| Announcing nodes | only nodes labelled `lab/role=app` | traffic for load balancer addresses enters on `k8s-app`; `k8s-cp` carries `node.kubernetes.io/exclude-from-external-load-balancers`, and `k8s-db` is reserved for PostgreSQL |
| Namespace | `metallb-system`, Pod Security level `privileged` | the speaker needs host networking and raw sockets to answer ARP requests |

kube-proxy runs in iptables mode, so MetalLB needs no `strictARP` setting; that is only required in IPVS mode. Neither the controller nor the speaker tolerates the `k8s-db` taint, so neither runs there.

Because only `k8s-app` announces addresses, a load balancer address stops answering while `k8s-app` is down. For this lab that is the intended trade-off: the entry point stays on the application node.

To check it end to end, create a throwaway service and call it from the host:

```
kubectl create deployment lb-test --image=nginx:stable
kubectl rollout status deployment lb-test --timeout=120s
kubectl expose deployment lb-test --type=LoadBalancer --port=80
kubectl get service lb-test
curl -sS --max-time 5 --retry 10 --retry-delay 1 --retry-all-errors http://10.77.0.200 | head -4
kubectl delete service,deployment lb-test
```

`kubectl rollout status` waits until the nginx pod is running, so the request has something to answer it. `kubectl get service lb-test` should show `10.77.0.200` under `EXTERNAL-IP` straight away, but the speaker takes a moment to start answering for the new address, so `curl` retries for up to ten seconds; it should print the start of the nginx welcome page.

To see which node answers for the address, look at the service's events and at the host's ARP table:

```
kubectl describe service lb-test | grep nodeAssigned
ip neigh show 10.77.0.200
```

The event should name `k8s-app`, and the MAC address should be `k8s-app`'s, `52:54:00:4b:38:13`.

<details>
<summary>The same installation by hand</summary>

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig

helm repo add metallb https://metallb.github.io/metallb
helm repo update

kubectl create namespace metallb-system
kubectl label namespace metallb-system \
  pod-security.kubernetes.io/enforce=privileged \
  pod-security.kubernetes.io/audit=privileged \
  pod-security.kubernetes.io/warn=privileged

helm upgrade --install metallb metallb/metallb --version 0.16.1 \
  --namespace metallb-system \
  --server-side=false \
  -f addons/metallb/values.yaml --wait
```

Then copy `addons/metallb/address-pool.yaml.j2`, replace `{{ metallb_address_range }}` with `10.77.0.200-10.77.0.220`, and apply it with `kubectl apply -f`. If the apply is rejected by the MetalLB webhook, wait a few seconds for its certificate to be ready and try again.

</details>

### metrics-server (resource metrics)

metrics-server collects CPU and memory usage from every kubelet and serves it through the Kubernetes metrics API, which `kubectl top` and the Horizontal Pod Autoscaler read.

| Setting | Value | Why |
|---|---|---|
| Chart | metrics-server 3.14.0, from the Kubernetes SIGs repository | the upstream chart |
| Namespace | `kube-system` | where the metrics API is conventionally served from |
| Kubelet TLS | verified; **no** `--kubelet-insecure-tls` | the playbook gives every kubelet a serving certificate signed by the cluster CA (see [What the playbook does](#what-the-playbook-does)), which metrics-server trusts through its service account. Clusters with self-signed kubelet certificates usually need `--kubelet-insecure-tls`; this one does not |
| Extra arguments | none (`args: []` in `addons/metrics-server/values.yaml`) | the chart's defaults already pick the node's `InternalIP`, which is in each kubelet certificate |

metrics-server tolerates no taints, so it runs on `k8s-app`.

The playbook waits until the metrics API reports `Available` and `kubectl top nodes` lists all three nodes. To check it yourself:

```
kubectl get apiservice v1beta1.metrics.k8s.io
kubectl top nodes
kubectl top pods -A
```

If metrics-server could not verify a kubelet certificate, its log would show `x509` errors and the API would stay unavailable:

```
kubectl -n kube-system logs deployment/metrics-server | grep -i x509
```

<details>
<summary>The same installation by hand</summary>

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig

helm repo add metrics-server https://kubernetes-sigs.github.io/metrics-server/
helm repo update

helm upgrade --install metrics-server metrics-server/metrics-server --version 3.14.0 \
  --namespace kube-system \
  --server-side=false \
  -f addons/metrics-server/values.yaml --wait

kubectl wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=180s
kubectl top nodes
```

</details>

### Envoy Gateway (entry point)

Envoy Gateway implements the Kubernetes Gateway API with Envoy as the proxy. It is the single entry point for traffic from the host: the load generator calls `http://10.77.0.200`, and HTTPRoutes send each request to the right Service.

It was chosen over lighter alternatives for what it records when a backend fails. Every Envoy access log line carries `response_flags` such as `UC` (upstream connection terminated) or `UF` (upstream connection failure) and a `response_code_details` field, which tell apart a pod that died mid-request, a refused connection and a Service with no ready pods.

What the playbook creates, from `addons/envoy-gateway/`:

| Object | Setting | Why |
|---|---|---|
| Gateway API and Envoy Gateway CRDs | from the `gateway-crds-helm` chart, applied with server-side apply when they differ | the Envoy Gateway documentation installs CRDs separately from the controller, so that upgrades update them (Helm only installs CRDs on first install); the controller chart is then installed with `--skip-crds` |
| Controller | release `eg` of `gateway-helm` v1.9.3 in `envoy-gateway-system` | the current stable release (see the version note below) |
| `EnvoyProxy` `lab` | one proxy replica, only on nodes labelled `lab/role=app` | the proxy runs on the node that MetalLB announces from |
| Proxy log level | `warn` for every Envoy component (`logging.level.default`) | as in production: Envoy's own messages are kept to warnings and errors, and the proxy log is mostly access log lines |
| Proxy Service | type `LoadBalancer`, address pinned to `10.77.0.200` (`metallb.io/loadBalancerIPs`), `externalTrafficPolicy: Local` | a fixed address for the load generator; `Local` keeps the client address in the access logs |
| `GatewayClass` `eg` | uses the `lab` EnvoyProxy settings | |
| `Gateway` `lab` | HTTP on port 80, routes allowed from every namespace | the application's HTTPRoute can live in the application's namespace |

The pinned address is `gateway_address` in `ansible/group_vars/all.yml`, built from the network prefix in the inventory. The playbook waits for the Gateway to report `Programmed` and checks that it got that address.

Neither the controller nor the proxy tolerates the `k8s-db` taint, and the proxy is pinned to `k8s-app`.

> **Version note.** The Envoy Gateway compatibility matrix lists Kubernetes up to 1.36 for v1.9; this cluster runs 1.37. v1.10, the first release to list 1.37, was still a release candidate when this guide was written. The Gateway API resources used here are stable (`v1`), and the setup has been tested on 1.37. When v1.10 is released, set `envoy_gateway_version` to it and run `addons.yml`.

To check it end to end, route a throwaway service through the gateway:

```
kubectl create deployment gw-test --image=nginx:stable
kubectl expose deployment gw-test --port=80
kubectl apply -f - <<'EOF'
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: gw-test
spec:
  parentRefs:
    - name: lab
      namespace: envoy-gateway-system
  rules:
    - backendRefs:
        - name: gw-test
          port: 80
EOF
kubectl rollout status deployment gw-test --timeout=120s
curl -sS --max-time 5 --retry 10 --retry-delay 1 --retry-all-errors http://10.77.0.200 | grep -o '<title>.*</title>'
```

`curl` should print `<title>Welcome to nginx!</title>`. To see the access log, and what a failing backend looks like in it:

```
kubectl scale deployment gw-test --replicas=0
kubectl wait --for=delete pod -l app=gw-test --timeout=60s
curl -sS -o /dev/null -w '%{http_code}\n' http://10.77.0.200
for attempt in $(seq 15); do
  kubectl -n envoy-gateway-system logs -l gateway.envoyproxy.io/owning-gateway-name=lab -c envoy --tail=20 \
    | grep '"response_code":503' && break
  sleep 1
done
kubectl delete httproute,service,deployment gw-test
```

`kubectl wait` makes sure the pod is gone before the request; while it is still terminating it can answer normally. With no pods behind the Service, the gateway answers `503`. Envoy Gateway does not send the request anywhere: once the Service has no ready endpoints, it replaces the route with a fixed `503`, so the log line shows `"response_code_details":"direct_response"`, the `route_name` of the HTTPRoute and `"upstream_cluster":null`, and no response flag. Envoy writes access log lines in batches every few seconds, not at the moment of the request, so the loop looks for the line for up to fifteen seconds.

The access log is JSON, one line per request. Besides the status code it records `response_flags`, `response_code_details`, `upstream_host` (the pod that answered), `upstream_transport_failure_reason` and `connection_termination_details`, which together say why a request failed, and `x-request-id`, which ties the line to a trace. `downstream_remote_address` shows the real client address because the proxy Service uses `externalTrafficPolicy: Local`.

<details>
<summary>The same installation by hand</summary>

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig

helm template eg-crds oci://docker.io/envoyproxy/gateway-crds-helm --version v1.9.3 \
  --set crds.gatewayAPI.enabled=true \
  --set crds.envoyGateway.enabled=true \
  | kubectl apply --server-side --force-conflicts -f -

helm upgrade --install eg oci://docker.io/envoyproxy/gateway-helm --version v1.9.3 \
  --namespace envoy-gateway-system --create-namespace \
  --server-side=false --skip-crds \
  -f addons/envoy-gateway/values.yaml --wait
```

Then copy `addons/envoy-gateway/gateway.yaml.j2`, replace `{{ gateway_address }}` with `10.77.0.200`, apply it with `kubectl apply -f`, and wait for the Gateway:

```
kubectl wait --for=condition=Programmed gateway/lab -n envoy-gateway-system --timeout=300s
kubectl get gateway lab -n envoy-gateway-system
```

</details>

### Local storage for PostgreSQL

PostgreSQL keeps its data on the 80 GiB second disk of `k8s-db`, not on the system disk, so that database I/O does not compete with the node's own. Kubernetes sees that disk as a local PersistentVolume: no storage service runs in the cluster, and any pod that uses the volume is scheduled on `k8s-db`.

On the node (`data_disks` role, run by `site.yml`; the disk is listed in `ansible/host_vars/k8s-db.yml`):

| Setting | Value | Why |
|---|---|---|
| Disk | found by its serial number, `/dev/disk/by-id/virtio-lab-data` | names such as `vdb` depend on the order in which the kernel detects disks |
| Formatting | ext4 labelled `pg-data`, only when the disk is empty | the playbook never formats a disk that already holds a file system or a partition table; it stops instead |
| Reserved blocks | none (`-m 0`) | the 5% that ext4 keeps for root by default is of no use on a disk only PostgreSQL writes to |
| Inode tables and journal | initialised while formatting (`lazy_itable_init=0,lazy_journal_init=0`) | otherwise ext4 finishes this in the background after the first mount, writing to the disk while measurements may be running |
| Mount | `/mnt/disks/pg-data`, by label in `/etc/fstab`, with `noatime,nofail` | `noatime` avoids a metadata write on every read; `nofail` lets the node boot without the disk |
| Volume directory | `/mnt/disks/pg-data/volume` | it exists only on the mounted disk, so if the disk is not mounted the pod fails to start instead of writing the database to the system disk; it also keeps ext4's `lost+found` out of the volume. The playbook only creates it: when PostgreSQL starts, Kubernetes hands it to the database's group (`fsGroup`), and later runs leave that alone |

In the cluster (`local_storage` role, run by `addons.yml`, from `addons/local-storage/local-storage.yaml.j2`):

| Object | Setting | Why |
|---|---|---|
| `StorageClass` `local-disk` | provisioner `kubernetes.io/no-provisioner`, binding mode `WaitForFirstConsumer`, not the default class | the volumes are created by the playbook, not on demand; a claim is bound only once its pod is scheduled, so the scheduler accounts for the volume's node; nothing lands on it without asking for it by name |
| `PersistentVolume` `k8s-db-pg-data` | 75Gi, `ReadWriteOnce`, node affinity to `k8s-db` | a local volume must name its node; the capacity is a little below the formatted size |
| Reclaim policy | `Retain` | deleting the claim never deletes the data |

The PostgreSQL claim, in the next step, asks for `storageClassName: local-disk`.

To check it:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
kubectl get storageclass local-disk
kubectl get pv -l lab/disk
ssh $USER@10.77.0.12 'findmnt /mnt/disks/pg-data; df -h /mnt/disks/pg-data'
```

The volume is `Available` until PostgreSQL claims it. `findmnt` should show `/dev/vdb`, `ext4` and `noatime`.

<details>
<summary>The same setup by hand</summary>

On `k8s-db`:

```
sudo mkfs.ext4 -L pg-data -m 0 -E lazy_itable_init=0,lazy_journal_init=0 /dev/disk/by-id/virtio-lab-data
sudo mkdir -p /mnt/disks/pg-data
echo 'LABEL=pg-data /mnt/disks/pg-data ext4 defaults,noatime,nofail 0 2' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload
sudo mount /mnt/disks/pg-data
sudo mkdir /mnt/disks/pg-data/volume
```

From the host:

```
kubectl apply -f - <<'YAML'
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: local-disk
provisioner: kubernetes.io/no-provisioner
volumeBindingMode: WaitForFirstConsumer
reclaimPolicy: Retain
---
apiVersion: v1
kind: PersistentVolume
metadata:
  name: k8s-db-pg-data
  labels:
    lab/disk: pg-data
spec:
  capacity:
    storage: 75Gi
  volumeMode: Filesystem
  accessModes:
    - ReadWriteOnce
  persistentVolumeReclaimPolicy: Retain
  storageClassName: local-disk
  local:
    path: /mnt/disks/pg-data/volume
  nodeAffinity:
    required:
      nodeSelectorTerms:
        - matchExpressions:
            - key: kubernetes.io/hostname
              operator: In
              values:
                - k8s-db
YAML
```

</details>

## PostgreSQL and the postgres_air database

`site.yml` ends by running `database.yml`, which installs PostgreSQL 17 on `k8s-db`, restores [postgres_air](https://github.com/hettie-d/postgres_air), the sample database of an imaginary airline published by Henrietta Dombrovskaya, Boris Novikov and Anna Bailliekova with their book *PostgreSQL Query Optimization* (Apress), creates the indexes the authors publish for it, and creates the database user of the application. You can also run it on its own:

```
cd ansible
ansible-playbook database.yml
```

Like `addons.yml`, it runs on the host and needs no `sudo`.

### The postgres_air dump

The authors publish the 2024 edition as a 1.4 GB `pg_dump` file on Google Drive. The playbook downloads it once into `downloads/` at the repository root and checks it against a SHA-256 checksum pinned in `ansible/group_vars/all.yml`, so every rebuild of the lab restores exactly the same data. The file stays there when you destroy and recreate the VMs, and is not downloaded again.

Google Drive sometimes refuses files that many people downloaded recently, and links can change. If the download fails, the playbook stops and explains what to do: find the current link on the [postgres_air project page](https://github.com/hettie-d/postgres_air), download `postgres_air_2024.backup` in a browser, save it in `downloads/` and run the playbook again.

### The authors' indexes

The dump brings only the primary keys and the unique key on `booking.booking_ref`: none of the foreign keys and none of the columns that queries filter on are indexed. That is how the authors ship it, because creating indexes is one of the book's exercises. They publish the indexes they recommend in [`indexes.sql`](https://github.com/hettie-d/postgres_air/blob/19397feafe3f664533f162b724a08ed8f8b2ab6c/indexes.sql) in the project repository (BSD 3-Clause licence), and the lab applies that file as it stands, so the database is the one the book's authors tune, not one tuned for this benchmark.

| Setting | Value | Why |
|---|---|---|
| Source | `indexes.sql` from commit `19397fe` of the project (27 November 2024), downloaded into `downloads/postgres_air_indexes.sql` and checked against a SHA-256 checksum pinned in `ansible/group_vars/all.yml` | every rebuild creates the same indexes, like the dump; if the download fails, the playbook stops and explains where to get the file |
| Indexes | 36 of the file's 37 statements: 10 on `flight`, 8 on `account`, 4 on `passenger`, 3 each on `booking`, `booking_leg` and `boarding_pass`, 2 each on `frequent_flyer` and `phone`, 1 on `airport` | with the 11 that come with the dump, the schema has 47 indexes |
| Skipped | `bn_booking_id`, on the table `booking_name` | that table is created in one of the book's chapters and is not in the dump |
| Schema | applied with `search_path = postgres_air` | one statement names its table without the schema |
| When | after `pg_restore` and before `vacuumdb --analyze` | expression indexes such as `lower(last_name)` get their own planner statistics from `ANALYZE` |
| Cost | about five more minutes on the first run and about 5 GB on the data volume | most of it goes to the three largest tables, `boarding_pass`, `passenger` and `booking_leg` |

The playbook reads the index names from the file and creates, one statement at a time, only those that are missing, printing one line per index. It then checks that every index from the file exists.

### What the playbook creates

From `workloads/postgres/postgres.yaml.j2`, with the settings in `ansible/group_vars/all.yml`:

| Object | Setting | Why |
|---|---|---|
| Namespace `postgres` | pod security level `restricted` | the database runs without root, without privilege escalation and with every Linux capability dropped |
| Secret `postgres` | a random 32-character password, kept on the host in `ansible/artifacts/postgres-password` | created only when missing, because PostgreSQL reads the password only when it initialises an empty data directory |
| StatefulSet `postgres` | one replica, image `postgres:17.11-trixie`, on `k8s-db` only (node selector `lab/role=db` and a toleration for its taint) | the official image, pinned to a patch release so every rebuild runs the same server; postgres_air was dumped with PostgreSQL 17 |
| Data | a claim on the `local-disk` storage class, which binds the `k8s-db-pg-data` volume; `PGDATA` in a subdirectory of the volume | see [Local storage for PostgreSQL](#local-storage-for-postgresql) |
| Resources | requests 2 CPUs and 8Gi of memory, memory limit 8Gi, no CPU limit | a fixed memory budget for the server and its page cache; a CPU limit would throttle queries even when the node is idle |
| `/dev/shm` | 1Gi in memory | the container default of 64 MiB is too small for parallel queries on the larger tables, which would fail with `could not resize shared memory segment` |
| Root file system | read-only, with small writable directories for the socket and `/tmp` | nothing outside the data volume can be changed |
| Probes | `pg_isready` for start-up (up to 10 minutes), readiness and liveness | |
| Services | `postgres` (cluster IP) for clients, `postgres-hl` (headless) for the StatefulSet | clients use `postgres.postgres.svc:5432` |

Server settings, passed as `-c` options (`postgres_settings`):

| Setting | Value | Why |
|---|---|---|
| `shared_buffers` | 2GB | a quarter of the memory limit, the usual starting point |
| `effective_cache_size` | 6GB | what the planner may assume is cached by PostgreSQL and the operating system together |
| `maintenance_work_mem` | 512MB | faster index builds during the restore |
| `work_mem` | 16MB | memory per sort or hash operation before it spills to disk |
| `log_min_duration_statement` | 1s | logs every statement that takes a second or more, as many production servers do |
| `log_lock_waits` | on | logs sessions that wait longer than `deadlock_timeout` for a lock |

### The restore

The playbook keeps a note of its progress as a comment on the `postgres_air` database. After `pg_restore` the note names the dump and its checksum; once the indexes are created and the tables analysed, it also names the checksum of `indexes.sql`. The note decides what each run does:

| The note | What the playbook does |
|---|---|
| missing, or names another dump | drops the database, if there is one, and does everything below |
| names the dump but not `indexes.sql` (an interrupted run, or a lab built before the indexes were added) | creates the missing indexes, then freezes and analyses the tables |
| names both | nothing; every step reports `ok` or `skipping` |

In full:

1. creates the `postgres_air` database;
2. copies the dump into the pod, onto the data volume, and checks its checksum there;
3. runs `pg_restore` with four parallel jobs, `--no-owner` and `--no-privileges` (as the authors advise, since the roles of their own server do not exist here), stopping at the first error;
4. records the first note and deletes the dump from the volume;
5. creates the authors' indexes (see [The authors' indexes](#the-authors-indexes));
6. runs `vacuumdb --freeze --analyze`: `pg_restore` does not bring the planner statistics, and freezing every row now means autovacuum will not rewrite the large tables later, in the middle of a measurement;
7. records the complete note.

It takes several minutes and Ansible prints nothing while the restore and `vacuumdb` run; the indexes appear one line each as they are created.

To check it:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
kubectl -n postgres get pods,pvc -o wide
kubectl -n postgres exec postgres-0 -c postgres -- psql -U postgres -d postgres_air -c '\dt+ postgres_air.*'
kubectl -n postgres exec postgres-0 -c postgres -- psql -U postgres -c '\l+ postgres_air'
kubectl -n postgres exec postgres-0 -c postgres -- psql -U postgres -d postgres_air -c "select count(*) as indexes, pg_size_pretty(sum(pg_relation_size(format('%I.%I', schemaname, indexname)))) as size from pg_indexes where schemaname = 'postgres_air'"
```

The pod runs on `k8s-db`, the claim `data-postgres-0` is `Bound` to `k8s-db-pg-data`, the tables of the `postgres_air` schema are listed with their sizes, and the schema has 47 indexes. To list them by table, `\di+ postgres_air.*` in `psql`.

To open a session from the pod, `kubectl -n postgres exec -it postgres-0 -c postgres -- psql -U postgres -d postgres_air`. Inside the pod, `psql` connects through the local socket and does not ask for the password.

### The application's database user

The application connects as its own user, `airline_app`, never as `postgres`. It only reads the airline's data, so that is all it may do (`airline_db` role, run by `database.yml` after the restore):

| Object | Setting | Why |
|---|---|---|
| Role `airline_app` | `LOGIN`, and none of `SUPERUSER`, `CREATEDB`, `CREATEROLE`, `REPLICATION` or `BYPASSRLS` | an ordinary user |
| Privileges | `CONNECT` on the `postgres_air` database, `USAGE` on the `postgres_air` schema, `SELECT` on its tables; nothing else | the data stays exactly as restored while the benchmark runs, so every run of the incident reads the same rows |
| Database `postgres_air` | the default `CONNECT` and `TEMPORARY` privileges of `PUBLIC` revoked | only the users named here can connect |
| Password | 32 random characters, generated once and kept on the host in `ansible/artifacts/airline-app-password` | sent to PostgreSQL through standard input, so it never appears on a command line |
| Namespace `airline` | pod security level `restricted` | where the application runs |
| Secret `airline-db` in `airline` | keys `username` and `password` | created only when missing; the application reads its credentials from it |

The role is created only when missing. Each run compares the user's attributes and privileges with the list above and puts them right if anything differs, for example after the database is restored again, which drops its privileges. On a lab that matches, nothing changes.

To check it, from the repository root:

```
kubectl -n airline get secret airline-db
kubectl -n postgres exec postgres-0 -c postgres -- psql -U postgres -d postgres_air -c '\du airline_app' -c '\dp postgres_air.flight'
kubectl -n postgres exec -it postgres-0 -c postgres -- psql -h 127.0.0.1 -U airline_app -d postgres_air \
  -c 'select count(*) from postgres_air.flight' \
  -c 'update postgres_air.flight set status = status where false'
```

The last command asks for the password in `ansible/artifacts/airline-app-password`, because it connects over TCP like the application does. The count works and the update fails with `permission denied for table flight`.

## Telemetry with Elastic Cloud

The models in the benchmark investigate the incident through Elastic Cloud Serverless (Observability, Complete tier), so everything the cluster knows about it has to get there. Inside the cluster, the [OpenTelemetry Operator](https://opentelemetry.io/docs/kubernetes/operator/) deployed with the Elastic Distribution of OpenTelemetry (EDOT) collects pod logs, Kubernetes events, node and cluster metrics, and application traces and JVM metrics, alongside the [host telemetry collector](#host-telemetry-collector) on each VM. `site.yml` installs it after PostgreSQL and before the application, so the application starts already instrumented; `ansible/telemetry.yml` manages this part on its own:

```
cd ansible
ansible-playbook telemetry.yml -K
```

`-K` is needed because the playbook reads the Elastic settings and the ingest API key from the VMs, where `site.yml` left them. If the lab was built without an Elastic OTLP endpoint or API key, it says so and installs nothing: there would be nowhere to send the data.

### The operator and collectors

| Setting | Value | Why |
|---|---|---|
| Chart | `opentelemetry-kube-stack` 0.16.0 from `https://open-telemetry.github.io/opentelemetry-helm-charts`, release `opentelemetry-kube-stack` in `opentelemetry-operator-system` | installs the OpenTelemetry Operator, its CRDs, the node collector DaemonSet, the cluster collector Deployment and the EDOT `Instrumentation` resource |
| Namespace | `opentelemetry-operator-system`, pod security level `privileged` | the node collectors read pod log files from `/var/log/pods` on each node |
| Base EDOT values | `managed_otlp/values.yaml` from tag `v9.5.7` of `elastic/elastic-agent`, downloaded into `downloads/edot-managed-otlp-v9.5.7.yaml` | Elastic's official configuration for shipping OTLP traces, metrics and logs to a managed OTLP endpoint |
| Lab overrides (`addons/otel-operator/values.yaml`) | `clusterName: lab`, self-signed webhook certificate (`certManager.enabled: false`, `autoGenerateCert.recreate: false`), `lab/role=db:NoSchedule` toleration on the node collector DaemonSet, `lab/role NotIn [db]` node affinity on the operator and cluster collector, `hostMetrics` disabled on the DaemonSet | `lab` matches the `k8s.cluster.name` sent by the host collectors; the DaemonSet runs on `k8s-db` so PostgreSQL's logs and kubelet stats are collected while cluster-level components stay off `k8s-db`; disabling the DaemonSet's `hostMetrics` preset avoids duplicating the 15-second host metrics already sent from each VM |
| Credentials | the `elastic-secret-otel` secret (`elastic_otlp_endpoint` and `elastic_api_key`), created through standard input and replaced only when either value changes | the API key never appears on a command line or in a tracked file; rotating the secret restarts the collectors automatically |

The node collector DaemonSet runs on every worker node, `k8s-app` and `k8s-db`, while the cluster collector Deployment gathers cluster-wide state (`k8s_cluster`, including pod phase, restart counts and termination reasons such as `OOMKilled`) and Kubernetes events.

### What is collected and instrumented

| Namespace | What reaches Elastic | Auto-instrumentation |
|---|---|---|
| `airline` | the application's container logs and Kubernetes events, plus the traces, JVM runtime metrics (heap and non-heap pools, GC, threads) and logs from the EDOT Java agent | `instrumentation.opentelemetry.io/inject-java` set on the `airline` namespace, pointing to the EDOT `Instrumentation` resource; the operator appends `-javaagent:…` to `JAVA_TOOL_OPTIONS` when the pod starts, without modifying the image |
| `postgres` | PostgreSQL's container log, including every statement taking a second or more, and its Kubernetes events | none: the playbook ensures no `inject-java` annotation is present |
| `envoy-gateway-system` | Envoy's JSON access log, one line per request (with `response_flags` such as `UC` and `UF`), and the gateway's events | none: the playbook ensures no `inject-java` annotation is present |

### PostgreSQL's own metrics

PostgreSQL's statistics views (connections, transactions, cache hits, table and index sizes, locks) reach Elastic through a small OpenTelemetry Collector running the [PostgreSQL receiver](https://pkg.go.dev/github.com/open-telemetry/opentelemetry-collector-contrib/receiver/postgresqlreceiver) (`postgres_metrics` role, `workloads/postgres-metrics/postgres-metrics.yaml.j2`):

| Object | Setting | Why |
|---|---|---|
| Database user `monitoring` | `LOGIN`, the built-in `pg_monitor` role, `CONNECT` on the `postgres` and `postgres_air` databases; no access to the airline's tables | reads statistics, never data; checked and put right on every run, like `airline_app` |
| Password | 32 random characters, kept on the host in `ansible/artifacts/postgres-monitoring-password` and in the `postgres-metrics` secret | |
| Deployment `postgres-metrics` in `postgres` | `otel/opentelemetry-collector-contrib` 0.164.0, the same version as the host collectors; only on `k8s-app`; non-root, read-only root file system | `k8s-db` is kept for PostgreSQL |
| Collection | every 15 seconds, from `postgres_air` through the `postgres` service | the same interval as the host metrics |
| Export | over OTLP gRPC (`:4317`) to the `kube-stack` node collector Service in `opentelemetry-operator-system` | the Elastic API key stays in one place in the cluster |

The `pg_stat_statements` extension, which the receiver can use for per-query statistics, is not enabled: it needs a server restart and a change to the database the benchmark would rather leave as its authors publish it. Slow statements still reach Elastic through PostgreSQL's log.

### Checking it

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
kubectl -n opentelemetry-operator-system get pods -o wide
kubectl -n opentelemetry-operator-system get instrumentation
kubectl -n airline get pods
kubectl -n airline logs deployment/airline-api | head -1
kubectl -n postgres logs deployment/postgres-metrics --tail=5
```

A node collector runs on `k8s-app` and on `k8s-db`, while the operator and cluster collector stay off `k8s-db`. The first log line of `airline-api` must preserve `-Xmx1024m` ahead of the injected agent: `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m -javaagent:…` (checked automatically by `application.yml`). Within a minute or two, the application's traces, JVM metrics, `postgresql.*` metrics and container logs appear in Elastic.

## The airline-api application

`airline-api` is a small read-only web service over the postgres_air database, written for the benchmark: Java 25, Spring Boot 4.1, Spring Data JPA with Hibernate 7. It is the service whose incident the models investigate. Its source is in `app/`.

### What it does

| Endpoint | Answers with | Role in the benchmark |
|---|---|---|
| `GET /api/airports/{code}` | one airport | healthy traffic |
| `GET /api/airports/{code}/departures?date=` | the flights leaving that airport on a UTC day | healthy traffic |
| `GET /api/flights/{flightId}` | one flight, with its airports and aircraft | healthy traffic |
| `GET /api/bookings/{bookingRef}` | one booking, with its legs and passengers | healthy traffic |
| `GET /api/passengers?lastName=&page=` | passengers whose last name starts with the text given, 20 per page | slow on purpose: a decoy |
| `GET /api/reports/occupancy?airport=&from=&to=` | for each flight leaving the airport in the date range, its passengers and how many boarded, with the seat and boarding time of each | the source of the incident |

The healthy endpoints each answer with one or two queries that use the authors' indexes. The other two are written the way such code is often written, and each has a known flaw:

- **The passenger search** uses Spring Data's `findByLastNameStartingWithIgnoreCase`, which compares `upper(last_name)`. The authors index `last_name` and `lower(last_name)`, so neither index applies: each search scans the `passenger` table (21 million rows), either to fill the page or to count the matches for the page total. A rare prefix takes about three seconds. PostgreSQL logs these searches as slow statements. They are slow but never fail: this is the decoy.
- **The occupancy report** loads every boarding pass of each day with its passenger, booking leg, flight and airports (`JOIN FETCH`), keeps all of them in Hibernate's persistence context until the request ends, counts them in Java and returns the full passenger list. Its memory grows with the date range. The usual fix is to count in SQL (`GROUP BY`) and page the details.

Boarding passes only exist for flights up to 11 August 2024, the day before the dataset's "today", so reports ask for dates before that.

### The defect

The Deployment gives the container a memory limit of **512Mi** and sets `JAVA_TOOL_OPTIONS=-Xmx1024m`, the kind of setting that gets copied from another service. The JVM therefore believes it may grow its heap to 1 GiB, collects garbage lazily accordingly, and is killed by the kernel when the container reaches 512 MiB: the pod ends with `OOMKilled` and exit code 137, and the JVM never throws an `OutOfMemoryError`. Without the `-Xmx`, the JVM would size its heap at a quarter of the container limit, 128 MiB, so a large report would be expected to fail inside the JVM, with an `OutOfMemoryError` and an HTTP 500, rather than kill the container.

The defect is part of the lab on purpose, and the lab installs the application with it. Both values are in `ansible/group_vars/all.yml` (`airline_api_java_tool_options` and `airline_api_memory_limit`).

Measured on the host with the same limit (Docker `--memory 512m --memory-swap 512m`, no telemetry agent): idle at 255 MiB, a one-day report for JFK (7,671 passengers, 1.0 MB of JSON) leaves the container at 285 MiB, a seven-day report (6.4 MB) at 394 MiB, and a fourteen-day report kills it. In the lab the seven-day report is the one that kills the pod, because the EDOT Java agent adds to the baseline and the heap left by earlier reports adds up (see [Running it](#running-it)).

With 512Mi as both request and limit, and garbage collection left to its default, the JVM picks the Serial collector: it considers a container with less than 1,792 MiB a small machine, whatever `-Xmx` says.

### The image

`app/Dockerfile` builds the image in two stages, both on the same dated Debian image (`debian:trixie-20261123-slim`), so that a rebuild starts from the same base:

| Stage | Contents | Why |
|---|---|---|
| `build` | Debian's `openjdk-25-jdk-headless`, `curl` and `unzip`; the Maven Wrapper downloads Maven and the dependencies, then compiles the jar and splits it into layers (`java -Djarmode=tools -jar … extract --layers`) | Maven and the dependency download are cached between builds |
| final | Debian's `openjdk-25-jre-headless` only; the four layers of the jar (dependencies, Spring Boot loader, snapshot dependencies, application), least to most likely to change; user `airline`, uid and gid 10001, no shell | the image holds neither the compiler, Maven nor the source; a change to the code replaces only the small application layer |

The image sets no `JAVA_TOOL_OPTIONS` and no `-Xmx`: the defect lives in the Deployment, as it would in practice. Cloud Native Buildpacks (`spring-boot:build-image`) are not used because their memory calculator writes its own `-Xmx` into `JAVA_TOOL_OPTIONS`, which would change the incident.

GitHub Actions builds the image on every push to `main` that changes `app/` (`.github/workflows/airline-api-image.yml`) and publishes it to the GitHub Container Registry as `ghcr.io/<owner>/airline-api`, tagged with the commit hash. The run's summary shows the image's digest. The package must be public, so that the cluster can pull it without credentials; GitHub creates packages as private, so after the first build open the package's settings on GitHub and change its visibility to public. Actions and the container registry are free for public repositories.

The lab pulls the image **by digest**, set in `airline_api_image` in `ansible/group_vars/all.yml`, so every run of the benchmark uses exactly the same image even if the tag is rebuilt. A new digest makes an incident different from a calibrated battery, so move the lab to a new build only before calibrating and freezing a battery (see the [security note](#quick-start)). To move the lab to a new build, copy the digest from the run's summary, or read it with:

```
docker buildx imagetools inspect ghcr.io/<owner>/airline-api:$(git rev-parse HEAD) | awk '/^Digest:/ {print $2}'
```

then set it in `airline_api_image` and run `ansible-playbook application.yml`.

### The Maven Wrapper

`app/mvnw` and `app/.mvn/wrapper/maven-wrapper.properties` pin Maven 3.9.16 and the SHA-256 checksum of its distribution, so a build needs only a JDK. They come from the official `maven-wrapper-plugin`: `mvnw` and `mvnw.cmd` keep the plugin's own comments and its Apache License 2.0 header, as the plugin writes them. `app/update-wrapper.sh` generates them again in a Debian container, for example to change the Maven version:

```
MAVEN_VERSION=3.9.16 ./app/update-wrapper.sh
```

The wrapper only accepts the `.zip` distribution in its configuration. `mvnw` therefore needs `unzip` on the machine that runs it, to check the distribution against its SHA-256 checksum: without `unzip` it downloads the `.tar.gz` instead, whose checksum does not match the one recorded, and stops. The image's build stage installs `unzip` for that reason.

### What the application playbook creates

`application.yml`, run by `site.yml` after `database.yml`, applies `workloads/airline-api/airline-api.yaml.j2` (`airline_api` role):

| Object | Setting | Why |
|---|---|---|
| Deployment `airline-api` in `airline` | one replica, only on nodes labelled `lab/role=app`; image pinned by digest | the application shares its node with the gateway, away from the database |
| Memory | request and limit 512Mi, with `JAVA_TOOL_OPTIONS=-Xmx1024m` | the defect (see above) |
| CPU | request 500m, no limit | a CPU limit would throttle the JVM and change response times |
| Database credentials | `SPRING_DATASOURCE_USERNAME` and `SPRING_DATASOURCE_PASSWORD` from the `airline-db` secret | the URL, `jdbc:postgresql://postgres.postgres.svc:5432/postgres_air`, is in the application's own configuration |
| Security | non-root user 10001, no privilege escalation, every capability dropped, read-only root file system with a writable `/tmp` | meets the namespace's `restricted` pod security level |
| Probes | on the management port 8081, which the gateway does not expose: startup up to 3 minutes, readiness every 5 seconds, liveness every 10 seconds failing only after 6 misses in a row | a busy JVM is not restarted by its liveness probe, so when the pod dies it is the kernel that kills it |
| Service `airline-api` | port 80 to the container's port 8080 | |
| HTTPRoute `airline-api` | paths under `/api` on the `lab` gateway, request timeout 60 seconds | Envoy's default of 15 seconds would cut long reports with a `504` before the memory runs out, which would be a different incident |

Hibernate checks every mapped column against the database when the application starts (`spring.jpa.hibernate.ddl-auto=validate`); if one does not match, the application stops and its log names the column. The playbook waits for the Deployment to be ready, for the gateway to accept the route, and for `http://10.77.0.200/api/airports/JFK` to answer.

To check it from the host:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
kubectl -n airline get pods,svc,httproute -o wide
kubectl -n airline logs deployment/airline-api | head -3
curl -s http://10.77.0.200/api/airports/JFK; echo
curl -s -o /dev/null -w '%{http_code} %{size_download} bytes %{time_total}s\n' \
  'http://10.77.0.200/api/reports/occupancy?airport=JFK&from=2024-08-01&to=2024-08-01'
```

On a lab built without Elastic telemetry, the first log line is `Picked up JAVA_TOOL_OPTIONS: -Xmx1024m`; with the OpenTelemetry operator and EDOT, it also names the injected Java agent while preserving `-Xmx1024m` ahead of it, as shown in [Checking it](#checking-it). The report answers `200` with about 1 MB of JSON.

### Running the image outside the cluster

Any image can be tried on the host against the lab's database, for example before moving the lab to it. In one terminal:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
DIGEST=$(docker buildx imagetools inspect ghcr.io/<owner>/airline-api:$(git rev-parse HEAD) | awk '/^Digest:/ {print $2}')
kubectl -n postgres port-forward svc/postgres 15432:5432 >/dev/null &
SPRING_DATASOURCE_PASSWORD="$(cat ansible/artifacts/airline-app-password)" \
docker run --name airline-api --network host \
  --memory 512m --memory-swap 512m -e JAVA_TOOL_OPTIONS=-Xmx1024m \
  -e SPRING_DATASOURCE_URL=jdbc:postgresql://127.0.0.1:15432/postgres_air \
  -e SPRING_DATASOURCE_USERNAME=airline_app \
  -e SPRING_DATASOURCE_PASSWORD \
  -e SERVER_PORT=18080 -e MANAGEMENT_SERVER_PORT=18081 \
  ghcr.io/<owner>/airline-api@$DIGEST
```

The `--memory`, `--memory-swap` and `JAVA_TOOL_OPTIONS` options reproduce the pod's conditions; leave them out to run the application without the defect. In another terminal, `curl http://localhost:18080/api/...` calls it, and after a report that kills it, `docker inspect airline-api --format '{{.State.OOMKilled}} {{.State.ExitCode}}'` prints `true 137`. Remove the container with `docker rm airline-api` and stop the port forward with `kill %1`.

## Generating load

The incident happens under load: healthy traffic, the slow passenger search and occupancy reports over growing date ranges. [k6](https://grafana.com/docs/k6/) generates it from the host, in a container, against the gateway at `http://10.77.0.200`, as an outside client would. It is deliberately not part of `lab.sh` or the playbooks, and it does not run in the cluster: it does not compete with the application for the `k8s-app` node, and nothing about it appears in the cluster's telemetry.

### The data it uses

The healthy requests ask for airports, flights and bookings that exist. `load/extract-data.sh` reads them from the database once and writes `load/data.json`, which is kept in git so that every run asks for the same things:

```
export KUBECONFIG=$PWD/ansible/artifacts/kubeconfig
./load/extract-data.sh
```

| Key | Contents | How they are chosen |
|---|---|---|
| `airports` | 30 airport codes | the airports with the most departures |
| `flights` | 2,000 flight ids | ordered by the MD5 of the id, so the sample is spread across the table and the same every time |
| `bookings` | 2,000 booking references | the same way |
| `lastNamePrefixes` | 40 four-letter prefixes of last names | prefixes shared by at most 10 passengers, so a search returns less than one page and PostgreSQL has to read the whole table to find them |

The counts can be changed with `AIRPORTS`, `FLIGHTS`, `BOOKINGS` and `PREFIXES`. The prefixes need a pass over the 21 million passengers, so the script takes a little while.

### Running it

`./load/run.sh` on its own sends all three scenarios below, for standalone testing and calibration. With the [background traffic](#background-traffic) running, which is how the benchmark's incident is produced, it sends only the reports:

```
HEALTHY_RATE=0 DECOY_PER_MINUTE=0 ./load/run.sh
```

The steps assume an application that has served no reports since it started, as on a lab that has just been built. To produce the incident again, build the lab again rather than restart the application, as in [Reproducing the benchmark](#reproducing-the-benchmark): a restart stays in the cluster's history, and the models treat it as a change.

Envoy's access log, one line per request, is the record of which request was in flight when the application died. The kubelet rotates a container's log at 10 MiB, and `kubectl logs` reads only the current file, so to keep the whole run, collect it in another terminal from before the load starts until it ends:

```
kubectl -n envoy-gateway-system logs -f -l app.kubernetes.io/component=proxy -c envoy --tail=0 > envoy.log
```

It runs `load/airline.js` in the `docker.io/grafana/k6:2.3.0` image with host networking, as your own user, and writes everything into `load/results/<UTC start time>/` (kept out of git):

| File | Contents |
|---|---|
| `window.txt` | the UTC times at which the run started and finished: the window of the load, from which the battery's window is worked out (see [Reproducing the benchmark](#reproducing-the-benchmark)) |
| `settings.txt` | the settings given for this run and the k6 image |
| `k6.log` | k6's output, ending with its summary per scenario |
| `k6.json.gz` | every request with its timings and tags, for later analysis |

The script runs three scenarios at once:

| Scenario | What it sends | Default |
|---|---|---|
| `healthy` | airport (15%), departures for a random day between 26 May and 25 November 2024 (25%), flight (35%) and booking (25%) | 8 requests per second for 42 minutes |
| `decoy` | a passenger search for one of the rare prefixes, written as a person would type it (`Qzxa`) | 20 per minute, at most 4 at a time |
| `report` | one occupancy report for JFK per step, every two minutes, each ending on 4 August 2024 and covering the number of days of its step | starts after 1 minute; ten steps of 1 or 2 days, then 7, and twice 2, 2, 5 and 7, then 2 |

The pod is killed 3 times, at 21, 29 and 37 minutes into the load, in both the smoke-test calibration and the official incident. The JVM does not give back heap it has used, so after each report the container's memory stays where the report took it, and the reports add up. The initial small reports bring the memory close to the limit without killing the pod, so the healthy traffic and the decoy run steadily for a while before anything goes wrong. Then the seven-day reports push the container past its limit and kill the pod. Spacing kills too close together sends the pod into `CrashLoopBackOff`, because the kubelet doubles its wait before each restart (10, 20, then 40 seconds). The application's database pool has 10 connections; each search holds one for about three seconds and the report one for its whole run, and the limits above keep the total well below 10 while the application answers normally, so the decoy is slow without making other requests wait for a connection.

Every choice is drawn from the iteration's number and a fixed seed, not from the clock, so a second run sends the same requests in the same order. The requests carry an ordinary browser's `User-Agent` rather than k6's own, which would announce a load test.

Settings are environment variables, for example `DURATION=5m REPORT_DAYS=1,3 ./load/run.sh`:

| Variable | Default | Meaning |
|---|---|---|
| `TARGET` | `http://10.77.0.200` | where to send the requests |
| `DURATION` | `42m` | how long the healthy and decoy scenarios run |
| `HEALTHY_RATE` | `8` | healthy requests per second; `0` leaves the scenario out |
| `DECOY_PER_MINUTE` | `20` | passenger searches per minute; `0` leaves the scenario out |
| `DECOY_MAX_CONCURRENT` | `4` | passenger searches running at the same time, at most |
| `REPORT_AIRPORT` | `JFK` | the airport of the reports |
| `REPORT_LAST_DAY` | `2024-08-04` | the last day of every report; boarding passes stop on 11 August 2024 |
| `REPORT_DAYS` | `1,2,1,1,2,1,2,1,1,2,7,2,2,5,7,2,2,5,7,2` | the length in days of each report, in order, one every `REPORT_INTERVAL` |
| `REPORT_START` | `1m` | when the first report is sent |
| `REPORT_INTERVAL` | `120` | seconds from the start of one report to the start of the next |
| `DEPARTURES_FIRST_DAY`, `DEPARTURES_LAST_DAY` | `2024-05-26`, `2024-11-25` | the days the departures requests ask for |
| `RANDOM_SEED` | `20240813` | the seed of every choice |
| `USER_AGENT` | a Firefox on Linux | the `User-Agent` of every request |
| `K6_IMAGE` | `docker.io/grafana/k6:2.3.0` | the k6 image |

The count and minutes of the pod kills under these defaults, measured in the smoke-test calibration of 4 December 2026, are recorded in [section 2.2 of the specification](spec.md#22-planted-defect-calibration-and-incident-isolation).

### Background traffic

A real service is rarely idle before an incident and silent after it. `load/background.sh` keeps an ordinary day of traffic going on its own, for as long as you leave it, so that the incident happens in the middle of that day rather than at the moment the load starts:

```
./load/background.sh start
./load/background.sh status
./load/background.sh stop
```

It runs `load/background.js` in the same k6 image, as a detached container that Docker restarts with the host, with a seed taken from the start time: the `healthy` scenario at `BACKGROUND_RATE` requests per second (8 by default) and the `decoy` at `BACKGROUND_DECOY_PER_MINUTE` searches a minute (20 by default; `0` leaves it out), matching `./load/run.sh`'s defaults. The slow passenger search is then a lasting feature of the service, slow for hours before the incident and after it, as such a search would be in practice, rather than something that starts with it. Its log is capped at 20 MB, and it records nothing in `load/results/`.

> **Warning:** `./lab.sh down` does not stop this container, and with `--restart unless-stopped` and a 24-hour k6 duration it keeps running and comes back after a reboot. Stop it with `./load/background.sh stop` before `./lab.sh down` (see [step 8 of the quick start](#quick-start)).

With it running, the incident load sends only the reports, so that the total traffic matches the standalone load rates:

```
HEALTHY_RATE=0 DECOY_PER_MINUTE=0 ./load/run.sh
```

`HEALTHY_RATE=0` and `DECOY_PER_MINUTE=0` leave the corresponding scenario out of any run.

Hours of the healthy and decoy background traffic alone leave the application's restart count at zero: without the occupancy reports, its memory does not reach the limit.

## The benchmark harness

`harness/` holds the program that puts the models to work on the incident: a small Python project on [Pydantic AI](https://pydantic.dev/docs/ai/), which calls each provider's API directly and gives the model Elastic's telemetry tools through the Kibana Agent Builder MCP server (`{KIBANA_URL}/api/agent_builder/mcp`). It runs from the host in the `ghcr.io/astral-sh/uv` image, like k6, so the host needs nothing but Docker or Podman; `uv` installs the exact versions recorded in `harness/uv.lock`, and `harness/run.sh` mounts the repository root so commands can write directly under `docs/` when asked.

The models live in `harness/models.toml`, covering eight first-party providers (`anthropic`, `openai`, `google`, `meta`, `alibaba`, `moonshot`, `zai` and `deepseek`), every model called through its own maker's API, each with its exact model id and the prices used to work out what a run cost, in US dollars per million tokens, with the date they were checked, their source URL and dated screenshots in `docs/prices/`. Some providers charge more for a long prompt, such as above 100,000 or 272,000 input tokens: a `long` table under the prices gives that threshold (`above`) and the prices beyond it. The harness works out the cost of each request at the prices that apply to it, and records the largest request of every run (`largest_request_input_tokens`). Off-peak discounts and regional residency surcharges are ignored in favour of standard list prices so that what a run costs does not depend on the hour or client region it ran from.

The keys go in `harness/.env`, which is kept out of git and must be readable only by you:

```
cp harness/.env.example harness/.env
chmod 600 harness/.env
```

Fill in only what you need: the API key of each provider whose models you run, `MCP_URL` (`https://<your-project>.kb.<region>.<csp>.elastic.cloud/api/agent_builder/mcp`), and `MCP_API_KEY`, a dedicated **read-only** Elastic API key (`Authorization: ApiKey …`) scoped strictly to reading the lab's observability indices and data streams (`logs-*`, `metrics-*`, `traces-*`). Never reuse the ingestion key here.

Audit the MCP server's tools with `./harness/run.sh mcp` before running any model, and freeze an explicit `mcp_tools` allow-list in the battery file containing only deterministic, read-only query and discovery tools, such as `platform_core_list_indices`, `platform_core_get_index_mapping`, `platform_core_execute_esql`, `platform_core_get_document_by_id` and the `observability_get_*` tools; the audited list of 4 December 2026, with the reason each other tool is withheld, is in [`docs/decisions.md`](docs/decisions.md). Leave out LLM-backed tools such as `platform_core_generate_esql` or natural-language `platform_core_search` — otherwise Elastic's internal model would help write the queries — as well as any mutating or agent-invoking tools. The models see only the tools in `mcp_tools`; the others offered by the server are withheld and recorded under `mcp.withheld` in `manifest.json`. As an extra safeguard, the harness refuses to start if a tool listed in `mcp_tools` is marked as not read-only (`readOnlyHint: false`) or has a name that suggests an internal agent or data modification, and, when `mcp_tools` is omitted during exploratory checks, if the MCP server offers any such tool at all. Do not run Elastic's own agents before or during the battery; the 3 out-of-ranking reference runs of Elastic Agent Builder's default agent run only after the battery finishes, in the same project and over the same window. In the official battery only one completed, because the trial's model quota stopped the second (see [`docs/decisions.md`](docs/decisions.md)).

`harness/update-lock.sh` resolves the dependencies again and writes `harness/uv.lock`, for example after a change to `harness/pyproject.toml`; `harness/run.sh` refuses to start without it.

### Checking a model

Before a model takes part, check that it works through the harness at all:

```
./harness/run.sh models
./harness/run.sh check deepseek-flash
./harness/run.sh check qwen4-max
```

`check` runs three short steps against each model it is given, and prints, for each, whether it passed, how long it took, the tokens and what it cost:

| Step | Asks the model to | Passes when |
|---|---|---|
| `reply` | answer with one word | the word is in the answer |
| `tool` | add two numbers with a local tool | the tool was called and its result used |
| `mcp` | list the indices with the MCP server's `platform_core_list_indices`, the only tool it is offered | the tool was called without errors |

The `mcp` step also records the tools the MCP server offers, because the server can change between runs. `--skip-mcp` leaves it out. Everything goes into `harness/results/check-<UTC time>/`: one summary per model and every message exchanged in each step.

### Running a battery

A battery is a file in `harness/batteries/` (`dry-run.toml`, `test-warning.toml` for checking the near-limit warning on a single cheap model with `requests = 12` and `tool_calls = 20`, and `official.toml` for the full 17-endpoint, 68-run benchmark): the models, how many runs each gets with the MCP server (`mcp_runs`) and without any tools (`baseline_runs`), the seed of the order, the incident window, the prompts, the `mcp_tools` allow-list and the limits of each run.

```
./harness/run.sh run test-warning --plan
./harness/run.sh run dry-run --plan
./harness/run.sh run official --plan
./harness/run.sh run official
```

`--plan` prints the order of the runs and the user prompt, and calls nothing. A new battery refuses to start when `harness_commit` ends in `-modified` or is `unknown` (`the harness commit is <commit>; commit the harness before starting a battery, or pass --allow-modified for a dry run`); `--allow-modified` lets a dry run or a test start anyway and is recorded as `allow_modified` in `manifest.json`. The runs go one at a time, in rounds: each round holds one run of every model and mode that still has runs left, shuffled with the seed, so no model always runs first or last, and the same battery always runs in the same order.

Every run starts from scratch, with no memory of the others. It gets the system prompt for its mode, with the current time, and the same user prompt, written as a person who is not technical would report the problem, with the window in UTC. The prompts are in `harness/prompts/`:

| File | Used for |
|---|---|
| `user.md` | the report, in every run; `$window` becomes the window |
| `system-mcp.md` | runs with the MCP server: investigate with the tools, then answer under four headings |
| `system-baseline.md` | runs without tools: answer from the description alone, under the same headings |

In `official.toml`, each MCP run has a step and tool budget (`requests = 40` total model requests — up to 39 investigative requests plus 1 final synthesis request — and `tool_calls = 80`, including calls rejected for invalid arguments) together with three soft ceilings (`dollars = 5.0` at list price, `seconds = 2400` and `total_tokens = 4000000`), enforced without a hard dry cut in three stages:

1. **Initial notice** in `system-mcp.md`, stating `$requests` and `$tool_calls` and explaining that a warning will appear near the end and that tools will be withdrawn at the limit for a final synthesis turn.
2. **Single near-limit warning** (`budget_warning`), computed after the whole batch of parallel tool calls in that turn and appended once to the last tool result when at most 5 investigative requests or at most 10 tool calls remain (so `N` and `M` reflect what is left after the batch, and it is not sent if the batch reached a ceiling — the *"Time's up"* message is sent instead).
3. **Final synthesis turn (`user` message without tools, `time_up_injected = true`)**: triggered whenever any budget or ceiling is reached — recorded in `budget_reason` as `requests` (after 39 investigative requests), `tool_calls` (at the 80th tool call; excess parallel calls in that batch are discarded unexecuted and counted in `usage.discarded_tool_calls`), `dollars` (`US$ 5.0` reached), `seconds` (when `600` s / 10 minutes remain of `limits.seconds`), or `total_tokens` (past 90% of `limits.total_tokens`). The harness withdraws all tool definitions, sends the *"Time's up"* `user` prompt requesting the final diagnosis under the four required headings, and stops after that single reply (`budget_reached = true`).

Any reply sent without a tool call before the budget ends is taken immediately as the final answer. If the final reply contains leaked text-encoded tool markup (`dsml = true`, matching DSML tags such as `<｜｜DSML｜｜` and single- or double-bar variants rather than the loose word `"dsml"`, and trimming from the start of the tag) **or** attempted tool calls (`post_budget_tool_calls`), it counts as `answered` only if the remaining text contains at least two of the four diagnosis headings (`What happened`, `Root cause`, `Evidence`, `What to do`), each at the start of a line, optionally after spaces, Markdown `#`s, numbering (`1.` or `1)`), a list marker or bold/italic markers, and optionally followed by the closing marker and a colon (`## What happened`, `**What happened**`, `1. **Root cause:**` and `- **Root cause**:` count; a heading word in the middle of a sentence does not); otherwise it is classified as `no-answer` (`no_answer_reason = "dsml"` or `"tool-call-after-time-up"`), and an empty reply becomes `no-answer` (`no_answer_reason = "empty"`, or `"refusal"` when blocked by a content filter).

Each individual model request has a `600` s (10-minute) timeout and each MCP tool call has a `120` s timeout. A run counts as a model failure only on positive evidence: an empty answer, a refusal, DSML or post-budget tool call without at least two diagnosis headings, an exceeded context window (`context`), or a second `600` s model timeout within the same run (only when a previous attempt of that run also hit a model timeout). Any other error — including a first model timeout, MCP tool timeouts (`120` s), MCP transport errors, network disconnects, and provider HTTP errors (`401`, `402`, `403`, `404`, `408`, `429`, `5xx` or unclassified exceptions) — counts as `infra-error` (`failure_kind = "infrastructure"`), and the basis of every classification is recorded in `classification` (`rule`, `exception_type`, `http_status`, `message_excerpt`). A query Elastic rejects inside a tool return, for its syntax (an ES|QL `parsing_exception` or a KQL syntax error) or at verification (an ES|QL `verification_exception`, such as an unknown column), returns the error to the model normally, spends budget, and is tallied in `usage.tool_retries`, `usage.tool_calls`, `usage.mcp_calls`, `usage.syntax_errors` and `usage.syntax_error_rate` (`syntax_errors / mcp_calls`); permission errors and empty results are not syntax errors. Calls rejected before reaching the MCP server due to invalid arguments also spend the 80-tool budget (`usage.tool_calls`), are counted separately in `usage.invalid_args`, and are excluded from `usage.mcp_calls` and the denominator of `usage.syntax_error_rate`. Every run also records monotonic `seconds`, `model_seconds` and `tool_seconds`, `model_version` (and `usage.served_by`), `reasoning` (`configured`, `active`, `thinking_parts`, `reasoning_tokens`), `web_search_count` and `builtin_tools_used` (searches and count only; web search charges are not included in `cost_usd`).

Infrastructure failures (`infra-error`) receive **one immediate retry** (`attempt = 2`) and, if that also fails with `infra-error`, **one automatic final attempt at the end of the battery** (`attempt = 3`, `MAX_ATTEMPTS = 3`) on the same UTC day and `harness_commit` (archiving earlier transcripts, including that of an interrupted attempt, as `<run>.attempt-N.messages.json`, and logging each retry in `retries` with its `usage` and `cost_usd`; interrupted attempts leave `null` there). `report` prints the actual battery spend, every attempt included, apart from the mean cost per investigation. Run records, markers and the manifest are written to a temporary file, synced and renamed, so a power cut never leaves half a file; if an older run record or marker is not valid JSON, `--resume` keeps it as `<file>.invalid`, warns, and treats it as an interrupted attempt, and an invalid `manifest.json` stops the resume with a clear message. A run interrupted by a restart or power cut on the harness host leaves `<run>.started.json` on disk without a finished `<run>.json`; on `--resume`, the harness logs that interrupted attempt in `retries` (`phase = "interrupted"`, `classification.rule = "harness-interrupted"`), runs again as `attempt + 1` within the same 3-attempt cap, and `report` shows how many runs were interrupted per model. Model failures (`no-answer`, `context`) are never retried.

Everything goes into `harness/results/<battery>-<UTC time>/`:

| File | Contents |
|---|---|
| `battery.toml` | a copy of the battery as it ran |
| `manifest.json` | `started`, the battery, the models and their prices, the order, the hash of each prompt, `runtime` (`harness_commit` and library versions), the MCP tools offered and withheld, and any later-UTC-day `resumes` |
| `<run>.started.json` | transient marker written before `execute` (`id`, `attempt`, UTC `started` timestamp and `harness_commit`) and deleted as soon as `<run>.json` is saved; if left behind by a crash or power cut, `--resume` logs the attempt as interrupted |
| `<run>.json` | one per run: `outcome` (`answered`, `no-answer`, `context` or `infra-error`), `failure_kind`, `no_answer_reason`, `classification`, `dsml`, `post_budget_tool_calls`, `budget_reached`, `budget_reason`, `budget_warning`, `time_up_injected`, `attempts`, `retries`, `resumed_on_later_day` (when completed after a later-UTC-day resume), `seconds`, `model_seconds`, `tool_seconds`, `model_version`, `reasoning`, `usage`, `tools_used`, `tool_call_log`, `web_search_count`, `builtin_tools_used`, `cost_usd`, prompts and `answer` |
| `<run>.messages.json` | every message of the final attempt (earlier attempts are kept as `<run>.attempt-N.messages.json`) |

A battery that stops part of the way carries on with `--resume harness/results/<folder>`, which skips runs already recorded, recovers any run interrupted mid-execution (`<run>.started.json` without `<run>.json`) as `attempt + 1` with an `"interrupted"` retry entry, and finishes the rest; add `--retry-errors` when resuming on the same UTC day and `harness_commit` to run any remaining `infra-error` retries up to the 3-attempt cap. Resuming refuses a battery file that has changed since the first start, as well as a different `harness_commit` or a `-modified` or `unknown` one (`resume needs the same harness commit as the start of the battery (<commit>)`), unless the battery was started with `--allow-modified` and is resumed with it too. If a battery is resumed on a later UTC day with the same clean commit, it continues, records the resumption in `manifest.json` (`resumes`), flags the runs completed on that day with `resumed_on_later_day = true`, and displays a note below the ranking in `report`; end-of-battery retries still require the same UTC day.

### Calling an MCP tool yourself

`mcp` lists every tool offered by the MCP server when called with no arguments, prints a tool's input schema when given only its name, or calls the tool directly and prints what a model would see:

```
./harness/run.sh mcp
./harness/run.sh mcp platform_core_list_indices
./harness/run.sh mcp platform_core_execute_esql '{"query": "FROM logs-* | LIMIT 5"}'
```

It is the way to audit the server's tool list before freezing `mcp_tools`, see exactly what each tool gives the models, and check the evidence in the answer key against what Elastic holds.

### Blind grading, reporting and publishing

Five subcommands turn a finished battery into blind-graded tables, charts and sanitised public artefacts (full scoring rules live in [`spec.md`](spec.md)):

```
./harness/run.sh blind results/<folder>
./harness/run.sh report results/<folder> --scores results/<folder>-blind/scores.csv --key results/<folder>.key.json
./harness/run.sh publish results/<folder> --out docs/results/<folder> --transcripts-out docs/results/<folder>/runs \
  --scores results/<folder>-blind/scores.csv --key results/<folder>.key.json
./harness/run.sh answers docs/results/<folder> --agent docs/results/elastic-agent/run-1.json --html results/answers-print.html
./harness/run.sh publish-agent <exported conversation>.json ... --out docs/results/elastic-agent
```

- **`blind`** assigns each run a shuffled anonymous identifier (`mcp-001`, … and `control-001`, …), strips provider and model metadata, writes one markdown answer file per valid run plus a pre-populated `scores.csv` template in `results/<folder>-blind/`, and saves `results/<folder>.key.json` outside `docs/` (gitignored). The key stays out of `docs/` until the grades are frozen; it is then published with them, as `docs/results/<folder>/grading/key.json` next to the graded `grading/scores.csv`, with `git add -f`, because `.gitignore` lists `key.json`.
- **`report`** validates `scores.csv` against `spec.md`'s Dimension A/B rubric and remediation classes (`A`–`K`), merges scores with `key.json` and run telemetry, computes each model's mean Technical Score and mean cost across counted runs only (MCP runs that did not fail due to infrastructure, while keeping `valid_runs` strictly for Dimension B natural-language answers) — marking models affected by persistent `infra-error` runs with `mean of N runs (M infrastructure failures)` and listing any model with zero counted runs as `no result` outside the ranking — shows per-model counts of runs ended by the step/tool budget and by the cost, time and token ceilings, and writes `README.md`, `summary.csv`, `scores.csv`, `runs.csv` and `ranking.svg`.
- **`publish`** copies sanitised markdown answers, summary tables, `ranking.svg` and optional full JSON transcripts into the destination directory, redacting Elastic URLs, project/organisation identifiers, API keys, local paths and any extra `--redact` strings, and fails if a post-write scan finds any residual credential or endpoint pattern. With `--transcripts-out docs/results/<folder>/runs`, the run records and full message logs go into `runs/` next to the tables, with `manifest.json` and `battery.toml`; `key.json` is never copied there.
- **`answers`** builds `ANSWERS.md` in a published folder: every final answer, by model in ranking order, MCP runs first, then the control runs, then the Elastic agent run given with `--agent`, out of the ranking. `--out` writes it elsewhere, and `--html` also writes a print-ready HTML version, which a browser prints to `ANSWERS.pdf` (A4, numbered pages).
- **`publish-agent`** redacts conversations exported from Agent Builder for publication: it drops user identities and access-control data, applies the same redaction as `publish` and any extra `--redact` strings, and writes one JSON file per conversation into `--out`.

## Generated files

These are created while you follow this guide and are kept out of git, because they belong to your machine and your cluster (tracked reference documents such as `spec.md`, `docs/decisions.md` and `docs/prices/` stay in git):

| File | Created by | Contains | If it goes missing |
|---|---|---|---|
| `ansible/inventory.ini` | `lab-vms.sh create` | the VM addresses, user and SSH key | `sudo ./lab-vms.sh inventory` |
| `ansible/artifacts/kubeconfig` | the playbook | full administrator access to the cluster | copy it back from the control plane (below), or run the playbook again |
| `ansible/elastic-settings.yml` | the playbook, from your answers | the Elastic managed OTLP endpoint URL (not the API key) | asked again on the next run |
| `ansible/artifacts/otel-operator-values.yaml` | `telemetry.yml` | the merged EDOT and lab Helm values for `opentelemetry-kube-stack` | recreated by `telemetry.yml` or `site.yml` |
| `ansible/artifacts/postgres-password` | the playbook | the password of the `postgres` database user | read it back from the cluster: `kubectl -n postgres get secret postgres -o jsonpath='{.data.password}' \| base64 -d` |
| `ansible/artifacts/airline-app-password` | the playbook | the password of the `airline_app` database user | read it back from the cluster: `kubectl -n airline get secret airline-db -o jsonpath='{.data.password}' \| base64 -d` |
| `ansible/artifacts/postgres-monitoring-password` | the playbook | the password of the `monitoring` database user | read it back from the cluster: `kubectl -n postgres get secret postgres-metrics -o jsonpath='{.data.password}' \| base64 -d` |
| `downloads/postgres_air_2024.backup` | the playbook | the postgres_air dump | downloaded again by the next run |
| `downloads/postgres_air_indexes.sql` | the playbook | the authors' `indexes.sql` | downloaded again by the next run |
| `downloads/edot-managed-otlp-v9.5.7.yaml` | `telemetry.yml` | Elastic's reference Helm values for EDOT `v9.5.7` | downloaded again by the next run |
| `load/results/` | `load/run.sh` | the window, settings, output and request data of each load run | gone for good; keep the runs you will report on |
| `harness/.env` | you, from `harness/.env.example` | the providers' API keys, `MCP_URL` and the read-only `MCP_API_KEY` | copy the example again and fill it in |
| `harness/.cache/` | `harness/run.sh` | uv's download cache and the harness's Python environment | recreated by the next run |
| `harness/results/` | `harness/run.sh` | the summary, messages, blind pack (`key.json`) and reports of each check and battery | gone for good; keep the runs and `key.json` you will report on |
| `logs/` | `lab-vms.sh create` | the installer output of each VM | not needed once the VMs work |

Treat the kubeconfig, `key.json` (until blind grading finishes) and the database passwords with care: the kubeconfig controls the cluster. The Elastic ingest API key is not among these files; it is kept only on the VMs and in the cluster's `elastic-secret-otel` Secret.

`lab-vms.sh destroy` (and so `lab.sh down`) deletes the kubeconfig and the two database passwords, which belong to the cluster it deletes. The next run of the playbook creates new ones.

To get the kubeconfig back without running the playbook, copy the one the playbook left for your user on `k8s-cp` (use the control plane address from `ansible/inventory.ini`):

```
mkdir -p ansible/artifacts
scp $USER@10.77.0.11:.kube/config ansible/artifacts/kubeconfig
chmod 600 ansible/artifacts/kubeconfig
```

If you replace the repository files with a fresh copy, these are not in it. Keep them, or recreate them as above; keeping `downloads/` saves downloading the dump again.

## Starting again

```
./lab.sh down
./lab.sh up
```

or, step by step:

```
sudo ./lab-vms.sh destroy
sudo ./lab-vms.sh create
cd ansible
ansible-playbook site.yml -K
```

`destroy` deletes the database along with the `k8s-db` disks, and the kubeconfig and database passwords with the cluster; the files in `downloads/` stay, so the next run restores from them without downloading again.

## Troubleshooting

| Problem | What to do |
|---|---|
| The ISO download fails | The script explains where to find a link and asks for one. Without a terminal, run again with `ISO_URL=<link>`. |
| `OSINFO 'debian13' is not recognised` | Run with `OSINFO=linux2024`. |
| `10.77.0.0/24 is already reachable from this host` | Your LAN, a VPN or another virtual network already uses that range. Pick a free one with `NEW_NETWORK_PREFIX`, for example `10.78.0`. |
| `a network interface called virbr-k8slab already exists` | Set `BRIDGE_NAME` to another name of 15 characters or fewer. |
| `... is already in use` or `... is currently leased` | Another machine uses one of the VM addresses. Free it, or use another range. |
| `the DHCP range ... overlaps the load balancer addresses` | You pointed `NETWORK` at a network whose DHCP range covers `.200`–`.220`, such as libvirt's `default`. Use the lab's own network. |
| `network '...' is not a /24` | Set `NET_PREFIX` to the first three octets to use. |
| A VM fails to install | Read `logs/<vm>.log`, then `sudo ./lab-vms.sh destroy` and try again. |
| `Host key verification failed` | Run `sudo ./lab-vms.sh inventory` to record the host keys again, then retry. |
| `The connection to the server localhost:8080 was refused` | `KUBECONFIG` is not set in this terminal (each new terminal needs the `export` again), or it points to a file that does not exist, so kubectl falls back to an empty configuration. Run `echo $KUBECONFIG` and `ls -l "$KUBECONFIG"`, export it again from the repository root, or get the kubeconfig back as shown in [Generated files](#generated-files). |
| `dial tcp 10.77.0.11:6443: i/o timeout` | The control plane does not answer: the VMs are stopped, or the cluster was deleted and the kubeconfig is left over from it. `sudo ./lab-vms.sh status` tells which. Start stopped VMs with `sudo virsh start <vm>`; if they are `not defined`, build the lab again with `./lab.sh up`. |
| Ansible says `Could not match supplied host pattern` or lists no hosts | `ansible/inventory.ini` is missing. Run `sudo ./lab-vms.sh inventory`. |
| `helm upgrade calico` fails with `conflict with "operator" ... ipPools` | The release was installed by hand with server-side apply. Run `ansible-playbook addons.yml`, or the upgrade by hand with `--server-side=false`; later upgrades keep that mode. |
| `kubectl not found on this machine` or `helm not found` | Install the missing tool; see [Requirements](#requirements). |
| `kubectl is 1.xx but the cluster is 1.37` | Use a kubectl from 1.36 to 1.38. |
| `kubectl top` says `Metrics API not available` | Wait a minute after installation; if it persists, look for `x509` errors in the metrics-server log, which mean a kubelet serving certificate was not approved (run `site.yml` again). |
| `... has no disk with the serial number 'lab-data'` | The VM was created before `lab-vms.sh` gave the data disk a serial number. Recreate the VMs, see [Starting again](#starting-again). |
| `... already holds data ...; the playbook only formats an empty disk` | The data disk has a file system or partition table the playbook did not create. Check what is on it; to start from an empty disk, run `sudo wipefs -a /dev/disk/by-id/virtio-lab-data` on `k8s-db`, which deletes everything on it. |
| `unexpected local volumes: k8s-db-pg-data=Released` | The PostgreSQL claim was deleted; the data is kept (`Retain`). To use the volume again, delete it with `kubectl delete pv k8s-db-pg-data`, empty `/mnt/disks/pg-data/volume` on `k8s-db` if the data should go, and run `addons.yml`. |
| `Could not get 1 of the postgres_air files with the expected checksum` (or 2) | The message names each file that is missing. For the dump, Google Drive refused the download or the link changed; for `indexes.sql`, GitHub could not be reached. Follow the message: download the file from the [postgres_air project page](https://github.com/hettie-d/postgres_air), save it in `downloads/` under the name it gives, and run again. |
| `indexes from indexes.sql missing in postgres_air` | An index could not be created; the output of the task `Create each missing index from indexes.sql` names it. Run `database.yml` again: it creates only the missing ones. |
| `airline_app still does not have exactly read access to the postgres_air tables` | Someone changed the user or its privileges by hand in a way the playbook does not undo. Look at `\du airline_app` and `\dp postgres_air.*` in `psql`; `DROP ROLE airline_app` (after `REASSIGN OWNED`/`DROP OWNED` if it owns anything) and running `database.yml` again recreates it. |
| GitHub Actions says `The job was not started because your account is locked due to a billing issue` | The account's billing page (Settings, Billing and licensing, Payment information) shows `Invalid payment method - authorization hold failed`, sometimes with no payment method on file at all. Adding a valid card clears it; a run can still be refused for a few minutes afterwards, so retry it with `gh run rerun <run-id>`. Public repositories are not charged. |
| `airline_api_image in ansible/group_vars/all.yml must end in @sha256:<digest>` | Set `airline_api_image` to the image's digest; see [The image](#the-image). |
| `Wait for the application to be ready` times out | `kubectl -n airline get pods` and `kubectl -n airline describe pod -l app.kubernetes.io/name=airline-api`. `ImagePullBackOff`: the package on GitHub is still private, or the digest is wrong. `CrashLoopBackOff`: `kubectl -n airline logs deployment/airline-api --previous`; a line with `Schema validation: wrong column type` names the column whose mapping does not match the database. |
| The application pod restarts with `OOMKilled` | That is the defect doing its job, after an occupancy report with a long date range (see [The defect](#the-defect)). |
| `Call the application through the gateway` fails | `kubectl -n airline get httproute airline-api -o yaml` shows in `status.parents` whether the gateway accepted the route; check the gateway itself as in [Envoy Gateway](#envoy-gateway-entry-point). |
| The PostgreSQL pod stays `Pending` | `kubectl -n postgres describe pod postgres-0`. The claim needs the `k8s-db-pg-data` volume to be `Available`; see [Local storage for PostgreSQL](#local-storage-for-postgresql). |
| `pg_restore` stops with an error | The playbook drops the incomplete database on the next run and restores again. If the error repeats, it is in the output of the failed task. |
| `'...' is not an OTLP endpoint URL` | The Elastic managed OTLP endpoint was typed wrongly. Fix or delete `ansible/elastic-settings.yml` and run again to be asked again. |
| `missing port in address` in the EDOT collector logs | The Elastic managed OTLP endpoint was saved without a port (gRPC exporters require `:443`). `lab.sh` and the `elastic_settings` role now append `:443` automatically when omitted and rewrite `ansible/elastic-settings.yml`; run `ansible-playbook telemetry.yml -K` (or `./lab.sh up`) to update the saved file, replace `elastic-secret-otel` and restart the collectors. |
| `invalid root_path: stat /hostfs: no such file or directory` in the node collector logs | Elastic's `managed_otlp/values.yaml` defines `receivers.hostmetrics` (`root_path: /hostfs`) and binds it into the daemon collector's metrics pipeline even when `presets.hostMetrics.enabled: false` drops the `/hostfs` mount. The `otel_operator` role now strips `hostmetrics` from the daemon collector's `receivers` and pipelines when merging values and validates all rendered collector pipelines before installing (host metrics remain collected solely by `host_collector` on the VMs); run `ansible-playbook telemetry.yml -K` to re-merge and upgrade the release. |
| `bind: address already in use` in the node collector logs (for example `127.0.0.1:8888` or `127.0.0.1:13133`) | The EDOT node collector runs with `hostNetwork: true`, so it shares the VM's loopback ports with the systemd `otelcol-contrib` host collector. The `host_collector` role moves its internal telemetry to `127.0.0.1:18888` and health check to `127.0.0.1:13134`, and `otel_operator` checks rendered `hostNetwork` ports against them before installing; run `ansible-playbook telemetry.yml -K` to update the host collectors and restart the node collectors. |
| Nothing arrives in Elastic | Check the endpoint in `ansible/elastic-settings.yml`, then look for export errors with `journalctl -u otelcol-contrib` on a VM or `kubectl -n opentelemetry-operator-system logs -l app.kubernetes.io/component=opentelemetry-collector`. A wrong or revoked key shows up as `401` / `Unauthenticated`; replace it with `ansible-playbook telemetry.yml -K -e elastic_ask_key=true`. |
| `No Elastic OTLP endpoint or API key, so the OpenTelemetry operator and the PostgreSQL metrics collector are not installed.` | The lab was built without Elastic settings. Delete `ansible/elastic-settings.yml` and run `ansible-playbook telemetry.yml -K` (or `site.yml -K`) to be asked for the endpoint and the ingest API key, then run `ansible-playbook application.yml` so `airline-api` picks up Java auto-instrumentation. |
| `the OpenTelemetry node collectors run on ... nodes, fewer than the ... workers` | The node collectors do not tolerate the `lab/role=db` taint; check `collectors.daemon.tolerations` in `addons/otel-operator/values.yaml`. |
| `Find the EDOT Instrumentation resource` or `Wait for the operator and the cluster collector Deployments` times out | `kubectl -n opentelemetry-operator-system get pods` lists the operator and collector pods, and `kubectl -n opentelemetry-operator-system logs <pod>` shows why a pod or admission webhook is not ready; run `telemetry.yml` again once it is running. |
| `the first log line of airline-api does not preserve -Xmx1024m ahead of the Java agent` | Check the `Instrumentation` resource in `opentelemetry-operator-system` and the container environment of `deployment/airline-api` to verify that `JAVA_TOOL_OPTIONS` keeps `-Xmx1024m`. |
| No `postgresql.*` metrics in Elastic | `kubectl -n postgres logs deployment/postgres-metrics` shows connection errors to PostgreSQL (`password authentication failed`) or OTLP export errors to the node collector in `opentelemetry-operator-system`. |
| `the MCP server offers tools ... that trigger an agent or alter data` | Freeze an explicit `mcp_tools` allow-list of read-only, non-LLM tools in your battery file after auditing `./harness/run.sh mcp`. |
| `mcp_tools lists tools that trigger an agent or alter data` | Take the named tools out of `mcp_tools`: the models may only be given tools that read data. |
| `otelcol-contrib validate` fails | The output of the failed task names the wrong setting in the collector configuration. |
| A download fails in the playbook | Check that the version in `ansible/group_vars/all.yml` exists on the project's release page. |

## Licence

The code in this repository is licensed under the [Apache License 2.0](LICENSE). If you use or adapt it, keep the [NOTICE](NOTICE) file, and please cite the work as shown in [CITATION.cff](CITATION.cff) or with GitHub's "Cite this repository" button.
