#!/usr/bin/env bash
# Applies the cloud E2E Terraform root, choosing the largest VM size the account can launch.
# Each apply is idempotent against the run-scoped state. Writes the chosen size, its hourly
# cost estimate, and the budget-bounded acceptance timeout to GITHUB_OUTPUT.
set -Eeuo pipefail

CLOUD="${1:?usage: provision.sh aws|azure [terraform vars...]}"
shift
BUDGET_USD="${BUDGET_USD:-5}"
OVERHEAD_USD=0.05
MAX_ACCEPTANCE_MINUTES="${MAX_ACCEPTANCE_MINUTES:-240}"
[[ "$MAX_ACCEPTANCE_MINUTES" =~ ^[0-9]+$ ]] && [ "$MAX_ACCEPTANCE_MINUTES" -ge 1 ] && [ "$MAX_ACCEPTANCE_MINUTES" -le 240 ] \
    || { echo "Invalid acceptance timeout cap" >&2; exit 1; }

# size:vcpus:hourly compute USD (Linux on-demand, Canada Central)
case "${CLOUD}" in
    aws)
        SIZE_VAR=instance_type
        CANDIDATES=(m6a.4xlarge:16:0.7704 m6i.4xlarge:16:0.856 m6a.2xlarge:8:0.3852 m6i.2xlarge:8:0.428)
        ;;
    azure)
        SIZE_VAR=vm_size
        CANDIDATES=(
            Standard_D16as_v5:16:0.768 Standard_D16s_v5:16:0.856 Standard_D16as_v4:16:0.856
            Standard_D16s_v4:16:0.856 Standard_D16s_v3:16:0.888 Standard_D16ads_v5:16:0.92
            Standard_D16ds_v5:16:1.008 Standard_D16ds_v4:16:1.008 Standard_D16ls_v5:16:0.744
            Standard_D16lds_v5:16:0.848 Standard_F16s_v2:16:0.741
            Standard_D8as_v5:8:0.384 Standard_D8s_v5:8:0.428 Standard_D8as_v4:8:0.428
            Standard_D8s_v4:8:0.428 Standard_D8s_v3:8:0.444 Standard_D8ads_v5:8:0.46
            Standard_D8ds_v5:8:0.504 Standard_D8ds_v4:8:0.504 Standard_E8as_v5:8:0.496
            Standard_E8s_v5:8:0.552 Standard_E8as_v4:8:0.552 Standard_E8s_v4:8:0.552
            Standard_E8s_v3:8:0.584 Standard_E8ads_v5:8:0.576 Standard_E8ds_v5:8:0.632
            Standard_E8ds_v4:8:0.632
            Standard_D4as_v5:4:0.192 Standard_D4s_v5:4:0.214 Standard_D4as_v4:4:0.214
            Standard_D4s_v4:4:0.214 Standard_D4s_v3:4:0.222 Standard_D4ads_v5:4:0.23
            Standard_D4ds_v5:4:0.252 Standard_D4ds_v4:4:0.252 Standard_E4as_v5:4:0.248
            Standard_E4s_v5:4:0.276 Standard_E4s_v3:4:0.292
            Standard_B8ms:8:0.371 Standard_B8as_v2:8:0.371 Standard_B8s_v2:8:0.408
            Standard_B4ms:4:0.185 Standard_B4as_v2:4:0.186 Standard_B4s_v2:4:0.186
        )
        QUOTA_DIR="$(mktemp -d)"
        trap 'rm -rf "${QUOTA_DIR}"' EXIT
        if az vm list-usage --location "${AZURE_LOCATION}" -o json > "${QUOTA_DIR}/usage.json" \
            && az vm list-skus --location "${AZURE_LOCATION}" --resource-type virtualMachines --all -o json > "${QUOTA_DIR}/skus.json" \
            && AVAILABLE="$(jq -r --slurpfile usage "${QUOTA_DIR}/usage.json" '
                ($usage[0] | map({((if (.name | type) == "object" then .name.value else .name end) | ascii_downcase):
                    ((.limit | tonumber) - (.currentValue | tonumber))}) | add) as $free
                | .[]
                | select(.family != null)
                | select((.restrictions // []) | all(.type != "Location"))
                | "\(.name) \([$free[.family | ascii_downcase] // 0, $free.cores // 0] | min)"' "${QUOTA_DIR}/skus.json")"; then
            jq -r '.[] | select((.limit | tonumber) > 0)
                | "quota \(if (.name | type) == "object" then .name.value else .name end): \(.currentValue)/\(.limit)"' \
                "${QUOTA_DIR}/usage.json" | grep -Ei 'cores|family' || true
            FILTERED=()
            for candidate in "${CANDIDATES[@]}"; do
                IFS=: read -r size cpus _ <<< "${candidate}"
                free="$(awk -v s="${size}" '$1 == s {print $2; exit}' <<< "${AVAILABLE}")"
                if [ -n "${free}" ] && [ "${free}" -ge "${cpus}" ]; then
                    FILTERED+=("${candidate}")
                fi
            done
            [ "${#FILTERED[@]}" -gt 0 ] || { echo "No candidate Azure VM size has available quota"; exit 1; }
            CANDIDATES=("${FILTERED[@]}")
            echo "Azure VM sizes with quota: ${CANDIDATES[*]%%:*}"
        else
            echo "Could not read Azure quota; trying known sizes"
            CANDIDATES=(Standard_D8as_v5:8:0.384 Standard_D8s_v3:8:0.444 Standard_B4ms:4:0.185)
        fi
        ;;
    *)
        echo "Unknown cloud ${CLOUD}"
        exit 1
        ;;
esac

echo "PROVISIONED_AT=$(date +%s)" >> "${GITHUB_ENV}"
attempts=0
for candidate in "${CANDIDATES[@]}"; do
    IFS=: read -r size _ compute <<< "${candidate}"
    attempts=$((attempts + 1))
    echo "Provisioning ${CLOUD} VM ${size}"
    if terraform apply -auto-approve "$@" "-var=${SIZE_VAR}=${size}"; then
        hourly="$(jq -n "${compute} + ${OVERHEAD_USD} | . * 1000 | round / 1000")"
        # Keep the whole VM lifetime, including setup and teardown, inside the budget.
        minutes="$(jq -n "[${MAX_ACCEPTANCE_MINUTES}, ((${BUDGET_USD} * 0.8 / ${hourly}) * 60 - 30 | floor)] | min")"
        {
            echo "vm_size=${size}"
            echo "hourly_usd=${hourly}"
            echo "acceptance_minutes=${minutes}"
        } >> "${GITHUB_OUTPUT}"
        echo "Provisioned ${size} at about US\$${hourly}/h; acceptance limit ${minutes} minutes"
        exit 0
    fi
    echo "Provisioning ${size} failed"
    [ "${attempts}" -lt 4 ] || break
    sleep 10
done
echo "Could not provision a ${CLOUD} VM"
exit 1
