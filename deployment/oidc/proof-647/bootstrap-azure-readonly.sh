#!/usr/bin/env bash
# Owner-authorized proof-only UAMI and empty groups. No deployment, quota or registration.
set -euo pipefail
umask 077
mode=${1:-preview}
[[ "$mode" == preview || "$mode" == apply-readonly ]] || exit 2
: "${APPROVED_SUBSCRIPTION_ID:?Set verified personal subscription ID privately}"
[[ "$APPROVED_SUBSCRIPTION_ID" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]] || exit 2
export APPROVED_SUBSCRIPTION_ID
CONTROL=rag-cloud-control-oidc647
TARGET=rag-ephemeral-oidc647
IDENTITY=rag-oidc-proof-647-readonly
SUBJECT=repo:manavgup/rag_modulo:environment:rag-cloud-proof-azure
SCOPE="/subscriptions/$APPROVED_SUBSCRIPTION_ID/resourceGroups/$TARGET"
export CONTROL TARGET IDENTITY SUBJECT SCOPE AZURE_CORE_COLLECT_TELEMETRY=0 AZURE_CORE_OUTPUT=none
if [[ "$mode" == preview ]]; then
  printf 'Create only two empty Canada Central RGs: %s, %s; UAMI %s in control RG.\n' "$CONTROL" "$TARGET" "$IDENTITY"
  printf 'Issuer https://token.actions.githubusercontent.com; exact subject %s; audience api://AzureADTokenExchange.\n' "$SUBJECT"
  printf 'Reader only at %s, no subscription role, no quota/registration/write access.\n' "$SCOPE"
  exit 0
fi
az account set --subscription "$APPROVED_SUBSCRIPTION_ID"
[[ "$(az account show --query id -o tsv)" == "$APPROVED_SUBSCRIPTION_ID" ]]
[[ "$(az account show --query state -o tsv)" == Enabled ]]
[[ "$(az provider show --namespace Microsoft.ManagedIdentity --subscription "$APPROVED_SUBSCRIPTION_ID" --query registrationState -o tsv)" == Registered ]] || { echo 'Microsoft.ManagedIdentity not registered; stop for separate owner approval'; exit 1; }
for name in "$CONTROL" "$TARGET"; do
  [[ "$(az group exists --name "$name" --subscription "$APPROVED_SUBSCRIPTION_ID" -o tsv)" == false ]] || { echo 'Existing group or unable to verify absence; stop'; exit 1; }
done
az group create --name "$CONTROL" --location canadacentral --subscription "$APPROVED_SUBSCRIPTION_ID" \
 --tags project=rag-modulo purpose=oidc-control run_id=oidc647 --output none
az group create --name "$TARGET" --location canadacentral --subscription "$APPROVED_SUBSCRIPTION_ID" \
 --tags project=rag-modulo purpose=ephemeral-compose-smoke run_id=oidc647 --output none
az identity create --name "$IDENTITY" --resource-group "$CONTROL" --location canadacentral --subscription "$APPROVED_SUBSCRIPTION_ID" \
 --tags project=rag-modulo purpose=proof-readonly run_id=oidc647 --output none
az identity federated-credential create --name github-proof-readonly --identity-name "$IDENTITY" \
 --resource-group "$CONTROL" --subscription "$APPROVED_SUBSCRIPTION_ID" --issuer https://token.actions.githubusercontent.com \
 --subject "$SUBJECT" --audiences api://AzureADTokenExchange --output none
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
az identity show --name "$IDENTITY" --resource-group "$CONTROL" --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/identity.json"
az identity federated-credential list --identity-name "$IDENTITY" --resource-group "$CONTROL" --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/federation.json"
az group show --name "$TARGET" --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/group.json"
az resource list --resource-group "$TARGET" --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/inventory.json"
python3 - "$temp" <<'PY'
import json,os,pathlib,sys
p=pathlib.Path(sys.argv[1])
load=lambda name:json.loads((p/name).read_text())
identity=load("identity.json")
assert identity["name"]==os.environ["IDENTITY"]
assert identity["id"].lower()==(f'/subscriptions/{os.environ["APPROVED_SUBSCRIPTION_ID"]}/resourceGroups/{os.environ["CONTROL"]}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{os.environ["IDENTITY"]}').lower()
federation=load("federation.json")
assert len(federation)==1
assert federation[0]["name"]=="github-proof-readonly"
assert federation[0]["issuer"]=="https://token.actions.githubusercontent.com"
assert federation[0]["subject"]==os.environ["SUBJECT"]
assert federation[0]["audiences"]==["api://AzureADTokenExchange"]
group=load("group.json")
assert group["id"].lower()==os.environ["SCOPE"].lower()
assert group["location"]=="canadacentral"
assert group["tags"]=={"project":"rag-modulo","purpose":"ephemeral-compose-smoke","run_id":"oidc647"}
assert load("inventory.json")==[]
PY
PRINCIPAL=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["principalId"])' "$temp/identity.json")
[[ "$PRINCIPAL" =~ ^[0-9a-fA-F-]{36}$ ]]
az role assignment create --assignee-object-id "$PRINCIPAL" --assignee-principal-type ServicePrincipal \
 --role Reader --scope "$SCOPE" --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/assignment.json"
az role assignment list --assignee-object-id "$PRINCIPAL" --scope "$SCOPE" --include-inherited \
 --fill-principal-name false --subscription "$APPROVED_SUBSCRIPTION_ID" -o json > "$temp/assignments.json"
python3 - "$temp" <<'PY'
import json,os,pathlib,sys
p=pathlib.Path(sys.argv[1])
load=lambda name:json.loads((p/name).read_text())
identity=load("identity.json"); assignment=load("assignment.json")
assert assignment["principalId"]==identity["principalId"]
assert assignment["scope"].lower()==os.environ["SCOPE"].lower()
assert assignment["roleDefinitionId"].lower().endswith("/acdd72a7-3385-48ef-bd42-f606fba81ae7"), "Role is not built-in Reader"
assignments=load("assignments.json")
assert len(assignments)==1 and assignments[0]["id"].lower()==assignment["id"].lower(), "Unexpected grants; stop"
print("Exact proof UAMI, federated trust, empty target RG, and single scoped Reader assignment verified.")
print("Private GitHub environment identifiers (not credentials):")
print("AZURE_CLIENT_ID="+identity["clientId"])
print("AZURE_TENANT_ID="+identity["tenantId"])
print("AZURE_SUBSCRIPTION_ID="+os.environ["APPROVED_SUBSCRIPTION_ID"])
print("AZURE_TARGET_RESOURCE_GROUP="+os.environ["TARGET"])
print("Retain privately for exact cleanup: AZURE_READER_ASSIGNMENT_ID="+assignment["id"])
PY
