#!/usr/bin/env bash
# Choose storage for the containerless development infrastructure only.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if ! compose_version=$(docker compose version --short 2>/dev/null); then
    echo 'ERROR: Docker Compose V2 not found. Install docker-compose-plugin.' >&2
    exit 1
fi

if [[ "${CODESPACES:-}" != true ]]; then
    exec docker compose -f docker-compose-infra.yml "$@"
fi

# Require a release tested to clear driver_opts with the Compose !reset tag.
# Refuse an unknown/old parser rather than risking workspace bind reuse.
minimum=2.24.4
if [[ ! "$compose_version" =~ ^v?([0-9]+)\.([0-9]+)\.([0-9]+)([-+].*)?$ ]]; then
    echo "ERROR: Codespaces requires Docker Compose >= $minimum (cannot determine installed version)." >&2
    exit 1
fi
if (( 10#${BASH_REMATCH[1]} < 2 || (10#${BASH_REMATCH[1]} == 2 && (10#${BASH_REMATCH[2]} < 24 || (10#${BASH_REMATCH[2]} == 24 && 10#${BASH_REMATCH[3]} < 4))) )); then
    echo "ERROR: Codespaces requires Docker Compose >= $minimum for managed infrastructure volumes." >&2
    exit 1
fi

project=rag-modulo-codespaces
volume_keys=(postgres_data etcd_data rustfs_data milvus_data redis_data mcp_tools)
legacy_dirs=(postgres etcd rustfs milvus redis mcp_tools minio)

block() {
    printf 'Codespaces infrastructure storage guard: %s. No data was deleted or migrated.\n' "$1" >&2
    cat >&2 <<'GUIDANCE'
The selector manages only the rag-modulo-codespaces project. For a verified legacy
containerless project using the original base file, replace the placeholder with
its actual Compose project label and stop/remove the legacy containers using:
  docker compose -p <verified-legacy-project> -f docker-compose-infra.yml down
Do not pass -v or --volumes. If the legacy project used other Compose files or
profiles, use those exact files/profiles instead. Do not act on an unknown project.
Confirm all associated running and stopped legacy containers are removed, then
back up the correlated infrastructure data before moving it aside or explicitly
migrating it. Alternatively use a clean isolated Codespace.
GUIDANCE
    exit 1
}

check_foreign_containers() {
    local containers line name owner service
    # Several legacy services have fixed names, independent of project.
    # Refuse even stopped conflicting containers; never remove/reuse them.
    containers=$(docker ps -a --format '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}') || block 'cannot inspect Docker containers'
    while IFS= read -r line; do
        [[ -z "$line" ]] && continue
        # A missing project label must not shift the service into its slot.
        # Reject malformed rows rather than trusting ambiguous ownership.
        if [[ ! "$line" =~ ^([^\|]+)\|([^\|]*)\|([^\|]*)$ ]]; then
            block 'malformed Docker container listing'
        fi
        name=${BASH_REMATCH[1]}
        owner=${BASH_REMATCH[2]}
        service=${BASH_REMATCH[3]}
        [[ "$owner" == "$project" ]] && continue
        case "$name" in
            minio|milvus-etcd|milvus-standalone|redis|mcp-context-forge)
                block "container $name belongs to another or unknown Compose project (${owner:-unknown})" ;;
        esac
        # In the dedicated Codespaces daemon, reject another project's
        # infrastructure services even when fixed-name services are absent.
        # Compose project names can be changed via .env, so do not infer
        # ownership from a workspace basename or shell variables.
        case "$service" in
            postgres|rustfs-volume-init|minio|milvus-etcd|milvus-standalone|createbuckets|mlflow-server|redis|mcp-context-forge)
                block "foreign infrastructure container $name exists (project: ${owner:-unknown})" ;;
        esac
    done <<< "$containers"
}

# Do not accept global compose flags here: the project and file list are fixed
# deliberately. COMPOSE_PROFILES may be used to enable optional services.
if [[ $# -eq 0 || "$1" == -* ]]; then
    echo 'Usage: scripts/infra-compose.sh <compose command> [args]' >&2
    exit 2
fi

case "$1" in
    up|start|restart|run|create|scale)
        # Old workspace bind paths may contain an existing DB, S3 objects or
        # correlated Milvus metadata. Never silently detach any of them.
        if [[ -L volumes || ( -e volumes && ! -d volumes ) ]]; then
            block 'volumes is not an ordinary directory'
        fi
        for dir in "${legacy_dirs[@]}"; do
            path="volumes/$dir"
            if [[ -L "$path" || ( -e "$path" && ! -d "$path" ) ]]; then
                block "legacy path $path is not an ordinary directory"
            fi
            if [[ -d "$path" ]]; then
                existing=$(find "$path" -mindepth 1 -maxdepth 1 -print -quit) || block "cannot inspect $path"
                if [[ -n "$existing" ]]; then
                    block "legacy data found in $path"
                fi
            fi
        done

        check_foreign_containers

        # The distinct project avoids the old bind-backed names. If somebody
        # previously defined one of these exact new names with driver options,
        # fail rather than letting Compose silently use its old storage.
        existing_volumes=$(docker volume ls --format '{{.Name}}')
        for key in "${volume_keys[@]}"; do
            volume="${project}_${key}"
            if grep -Fxq -- "$volume" <<< "$existing_volumes"; then
                spec=$(docker volume inspect --format '{{.Driver}}|{{json .Options}}|{{index .Labels "com.docker.compose.project"}}|{{index .Labels "com.docker.compose.volume"}}' "$volume")
                if [[ "$spec" != "local|null|${project}|${key}" && "$spec" != "local|{}|${project}|${key}" ]]; then
                    block "volume $volume is not the expected managed local Compose volume"
                fi
            fi
        done
        ;;
    down)
        # This project uses real managed volumes. Unlike the old bind-backed
        # layout, `down -v` would delete persistent development data.
        for arg in "${@:2}"; do
            case "$arg" in
                --volumes|--volumes=*)
                    echo 'Codespaces storage guard: down with volume removal is not supported. Use ordinary down to preserve data.' >&2
                    exit 1 ;;
                --*) ;;
                -*v*)
                    echo 'Codespaces storage guard: down with volume removal is not supported. Use ordinary down to preserve data.' >&2
                    exit 1 ;;
            esac
        done
        # A clean managed stop must not claim success while a foreign stack
        # remains. Do not inspect legacy data paths or mutate foreign resources.
        check_foreign_containers
        ;;
esac

exec docker compose -p "$project" -f docker-compose-infra.yml -f docker-compose-infra.codespaces.yml "$@"
