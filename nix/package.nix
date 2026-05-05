{ lib, stdenv, python312, uv, makeWrapper, cacert }:

# ─────────────────────────────────────────────────────────────────────
# ansa-kg — uv workspace built into a single venv via plain mkDerivation.
#
# WHY THE TWO-STEP BUILD
# ----------------------
# `uv sync` needs network to resolve wheels; the Nix sandbox blocks
# network unless the derivation is fixed-output. We split:
#
#   1. `vendor` — FOD. Materializes a flat directory of upstream .whl
#       files via `uv pip download`. Wheel filenames are content-stable
#       (PyPI doesn't change a published wheel), so the FOD hash is
#       stable as long as `uv.lock` stays put. (uv's own cache layout
#       was observed to hash non-deterministically — flat wheels avoid
#       that surface entirely.)
#   2. `final`  — normal derivation. Creates a venv and installs from
#       the local wheel dir with `uv pip install --no-index
#       --find-links=$vendor`. Network-free, fully sandboxed.
#
# When `uv.lock` changes, only the `vendor` hash needs updating — Nix
# prints the new hash on mismatch.
#
# OCRMYPDF / PyMuPDF
# ------------------
# ocrmypdf is intentionally NOT a Python dep; the systemd unit prepends
# `pkgs.ocrmypdf` to PATH. PyMuPDF ships a manylinux wheel with its own
# MuPDF .so — no nixpkgs-side native chain required. If a future uv.lock
# pin lacks a manylinux wheel for either, this assumption breaks.
# ─────────────────────────────────────────────────────────────────────

let
  workspaceSrc = lib.cleanSourceWith {
    src = ../.;
    filter = path: type:
      let base = baseNameOf (toString path); in
      !(lib.hasSuffix ".db" base)
      && !(lib.hasSuffix ".db-journal" base)
      && base != ".venv"
      && base != "__pycache__"
      && base != ".pytest_cache"
      && base != ".ruff_cache"
      && base != ".mypy_cache"
      && base != "node_modules"
      && base != "build"
      && base != "dist"
      && base != ".git";
  };

  vendor = stdenv.mkDerivation {
    pname = "ansa-kg-vendor";
    version = "0.1.0";
    src = workspaceSrc;

    nativeBuildInputs = [ python312 uv cacert ];

    SSL_CERT_FILE = "${cacert}/etc/ssl/certs/ca-bundle.crt";

    dontConfigure = true;
    dontInstall = true;
    dontFixup = true;

    buildPhase = ''
      runHook preBuild
      export HOME=$TMPDIR/home
      mkdir -p "$HOME"
      export UV_CACHE_DIR=$TMPDIR/uv-cache
      mkdir -p $UV_CACHE_DIR
      export UV_PYTHON=${python312.interpreter}
      export UV_PYTHON_DOWNLOADS=never
      export UV_NO_PROGRESS=1

      # Don't pass --no-install-project — we want uv to build the
      # workspace wheels too, which fetches build-system deps (hatchling)
      # into the cache so the offline final-build can reuse them.
      uv sync --frozen --no-dev --all-packages --no-editable
      rm -rf .venv

      # Drop subdirs that break determinism or aren't needed offline:
      #   interpreter-v* — embeds /nix/store/...-python3-... paths; uv
      #                    re-derives at offline-build time.
      #   archive-v0    — extracted wheel dirs use random per-extraction
      #                    IDs (e.g. `archive-v0/0GWvKUfs9B6eftKCz_hXF/`),
      #                    so the same wheel content lives at a different
      #                    path on every uv sync. The offline phase
      #                    re-extracts from wheels-v*/sdists-v* on demand,
      #                    landing on its own random IDs locally.
      #   builds-v*     — sdist build temp dirs, leaked artifacts.
      # Keep wheels-v*, sdists-v*, simple-v* (the deterministic, content-
      # addressed bits uv reads in --offline mode).
      rm -rf $UV_CACHE_DIR/interpreter-v* \
             $UV_CACHE_DIR/archive-v* \
             $UV_CACHE_DIR/builds-v*

      # Normalize before tar — file metadata otherwise drifts the archive.
      find $UV_CACHE_DIR -exec touch -h -d @$SOURCE_DATE_EPOCH {} +
      find $UV_CACHE_DIR -type d -exec chmod 0755 {} +
      find $UV_CACHE_DIR -type f -exec chmod 0644 {} +

      # Deterministic tar: sorted, zeroed owner/group, fixed mtime.
      tar \
        --sort=name \
        --mtime=@$SOURCE_DATE_EPOCH \
        --owner=0 --group=0 --numeric-owner \
        --format=ustar \
        -cf $out -C $UV_CACHE_DIR .
      runHook postBuild
    '';

    SOURCE_DATE_EPOCH = "315532800";

    outputHashMode = "flat";
    outputHashAlgo = "sha256";
    outputHash = lib.fakeHash;
  };
in

stdenv.mkDerivation (finalAttrs: {
  pname = "ansa-kg";
  version = "0.1.0";
  src = workspaceSrc;

  nativeBuildInputs = [ python312 uv makeWrapper ];

  PYTHONDONTWRITEBYTECODE = "1";
  SOURCE_DATE_EPOCH = "315532800";

  dontConfigure = true;
  # PyMuPDF MuPDF .so blobs were observed to hash non-deterministically
  # under stdenv's strip/patchELF passes. The wheels arrive runnable.
  dontStrip = true;
  dontPatchELF = true;

  buildPhase = ''
    runHook preBuild
    export HOME=$TMPDIR/home
    mkdir -p "$HOME"
    # Extract the vendor tarball into a writable cache dir.
    export UV_CACHE_DIR=$TMPDIR/uv-cache
    mkdir -p $UV_CACHE_DIR
    tar -xf ${vendor} -C $UV_CACHE_DIR
    export UV_PYTHON=${python312.interpreter}
    export UV_PYTHON_DOWNLOADS=never
    export UV_NO_PROGRESS=1
    export UV_OFFLINE=1

    uv sync --frozen --no-dev --all-packages --no-editable --offline
    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out

    find .venv -type d -name __pycache__ -exec rm -rf {} +
    find .venv -type f -name '*.pyc' -delete

    cp -r .venv $out/venv

    # uv-generated console scripts hardcode the venv's python path. They
    # point at /build/source/.venv/bin/python at this stage; rewrite them
    # to the final output path so the wrappers work post-install.
    for f in $out/venv/bin/*; do
      [ -f "$f" ] || continue
      [ -L "$f" ] && continue
      if head -c2 "$f" 2>/dev/null | grep -q '#!'; then
        sed -i "1s|^#!.*/python.*|#!$out/venv/bin/python|" "$f"
      fi
    done

    mkdir -p $out/bin
    makeWrapper $out/venv/bin/ansa $out/bin/ansa
    makeWrapper $out/venv/bin/uvicorn $out/bin/uvicorn

    runHook postInstall
  '';

  meta = with lib; {
    description = "ansa-kg: minimal plugin-extensible knowledge graph";
    homepage = "https://github.com/ryanressmeyer/ansa-kg";
    license = licenses.mit;
    platforms = platforms.linux;
    mainProgram = "ansa";
  };
})
