#!/usr/bin/env bash
# Choose storage for the containerless development infrastructure only.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ "${CODESPACES:-}" != true ]]; then
    exec docker compose -f docker-compose-infra.yml "$@"
fi

project=rag-modulo-codespaces
volume_keys=(postgres_data etcd_data rustfs_data milvus_data redis_data mcp_tools)
legacy_dirs=(postgres etcd rustfs milvus redis mcp_tools minio)

block() {
    printf 'Codespaces infrastructure storage guard: %s. Stop and back up the existing correlated infrastructure data before moving it aside or explicitly migrating it; alternatively use a clean isolated Codespace. No data was deleted or migrated.\n' "$1" >&2
    exit 1
}

# Do not accept global compose flags here: the project and file list are fixed
# deliberately. COMPOSE_PROFILES may be used to enable optional services.
if [[ $# -eq 0 || "$1" == -* ]]; then
    echo 'Usage: scripts/infra-compose.sh <compose command> [args]' >&2
    exit 2
fi

case "$1" in
    up|start|restart|run|create)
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

        # Several legacy services have fixed names, independent of project.
        # Refuse even stopped conflicting containers; never remove/reuse them.
        containers=$(docker ps -a --format '{{.Names}} {{.Label "com.docker.compose.project"}} {{.Label "com.docker.compose.service"}}')
        while read -r name owner service; do
            [[ -z "$name" || "$owner" == "$project" ]] && continue
            case "$name" in
                minio|milvus-etcd|milvus-standalone|redis|mcp-context-forge)
                    block "container $name belongs to another or unknown Compose project" ;;
            esac
            # Also catch legacy project-scoped services, including Postgres
            # and MLflow, before they can collide on the published host ports.
            if [[ "$owner" == "${COMPOSE_PROJECT_NAME:-${PWD##*/}}" ]]; then
                case "$service" in
                    postgres|rustfs-volume-init|minio|milvus-etcd|milvus-standalone|createbuckets|mlflow-server|redis|mcp-context-forge)
                        block "legacy project container $name exists" ;;
                esac
            fi
        done <<< "$containers"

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
esac

exec docker compose -p "$project" -f docker-compose-infra.yml -f docker-compose-infra.codespaces.yml "$@"
