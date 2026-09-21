# Bubblewrap Docker seccomp profile

`bwrap-seccomp.json` is derived from Moby's Apache-2.0 default seccomp profile
at commit `de2c5158b0d0203e9a29f2117f62e97b38813ecd`. The upstream file's SHA-256 is
`536529b665dd0972c37bfb569f5d4ac8a53592e7b00752bc39ff063ca9864c74`.

The only Vestry-specific rules are the first three entries in `syscalls`:

- allow `mount`, `pivot_root`, and `umount2`, which bubblewrap uses after it has
  entered its private user and mount namespaces;
- allow `clone` only when its namespace mask is exactly
  `CLONE_NEWNS | CLONE_NEWIPC | CLONE_NEWUSER | CLONE_NEWPID | CLONE_NEWNET`;
- apply the same exact `clone` rule to s390's alternate argument ordering.

The remainder of the file is the unmodified Moby default profile. Vestry does
not grant `CAP_SYS_ADMIN` or run the container as privileged.
