# Existing Debian and Ubuntu installations

Use the [installer or source checkout](../README.md#quick-start) for new installations. For machines already configured with the apt repository, check the candidate version first.

```bash
sudo apt update
apt-cache policy agent-harness
```

If the candidate is the version you want, run `sudo apt upgrade agent-harness`. A package on the [GitHub release page](https://github.com/TheElephantCoder/agent-harness/releases) does not guarantee an updated apt index. The v0.4.0 package was published separately.

The package installs a Node wrapper in `/usr/bin/harness` and the application under `/usr/lib/agent-harness/`. It needs Node 20+, Git, Bash and Python 3. Maintainers can run `bash scripts/build-deb.sh` on a Debian build host to create the package in `dist-deb/`.
