# Existing Homebrew installations

For new installations, follow the [quick start](../README.md#quick-start). On machines already using the formula, check the available version and upgrade through Homebrew.

```bash
brew update
brew info agent-harness
brew upgrade agent-harness
harness --version
```

The [formula](../Formula/agent-harness.rb) references a release tarball and checksum. The [release workflow](../.github/workflows/brew.yml) updates those values separately from publishing the tag. If the formula still points to an earlier release, verify the workflow before retrying.
