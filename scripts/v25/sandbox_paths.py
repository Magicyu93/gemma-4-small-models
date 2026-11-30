def sandbox_paths():
    """(workspace, tmp, bin, lib) of this task's sandbox. With the Docker sandbox: /workspace, /tmp, /usr/local/bin,
    /usr/local/lib/swe. Without a Docker daemon (the harness's subprocess sandbox, e.g. in a Kaggle notebook) each task
    has a folder with workspace/, tmp/ and venv/; the harness sets TMPDIR to its tmp/ and rewrites /workspace, /tmp and
    /usr/local/bin in shell command lines only, not inside a script, so the script has to find the folder itself."""
    tmp = os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
    root = os.path.dirname(tmp)
    if os.path.basename(tmp) == "tmp" and root != "/" and os.path.isdir(os.path.join(root, "workspace")):
        vbin = os.path.join(root, "venv", "bin")
        return (os.path.join(root, "workspace"), tmp, vbin if os.path.isdir(vbin) else "/usr/local/bin",
                os.path.join(root, "swe_lib"))
    return "/workspace", "/tmp", "/usr/local/bin", "/usr/local/lib/swe"
