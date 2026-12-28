"""Pure reviewed #833 proof adapter: no provider or cloud requests."""
import argparse,hashlib,pathlib,shutil

# Pin exact adapted #833 roots already independently reviewed; never patch arbitrary Terraform.
BASE_HASHES={
 'main.tf':'43e46610a915c25f065f028dbad56eda86d812295f2344c386f7e5fe14db8f0e',
 'variables.tf':'09d7230133581798a9fb74ea5925a4f2c01ba62619b61103a2c867e532dfa645',
 '.terraform.lock.hcl':'579cb502e548f67a65a36d73bc76f35dd8bce96f1985803a17d1b3c415252e0b',
}

def replace(text,old,new):
    if text.count(old)!=1:raise ValueError('Unexpected upstream Terraform source')
    return text.replace(old,new,1)

def adapt(src,dst):
    for name,h in BASE_HASHES.items():
        if hashlib.sha256((src/name).read_bytes()).hexdigest()!=h:raise ValueError('Base Terraform drift')
    if dst.exists():raise ValueError('No reuse of Terraform workdir')
    dst.mkdir(mode=0o700)
    s=(src/'main.tf').read_text()
    s=replace(s,'var.run_id == "oidc647" && self.location == var.location && self.name == "rag-ephemeral-oidc647"','var.run_id == "code647" && self.location == var.location && self.name == "rag-ephemeral-code647"')
    ssh='''  security_rule {
    name                       = "ssh-from-operator-only"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefix      = var.ssh_source_cidr
    destination_address_prefix = "*"
  }
'''
    s=replace(s,ssh,'')
    s=replace(s,'# Prevent the VM from starting before the explicit deny/allow rules attach.','# Prevent the VM from starting before explicit deny-all ingress attaches.')
    s=replace(s,'  admin_ssh_key {','''  # No inbound SSH; the generated public key is retained only as required by the Azure API.
  # The private half is destroyed before plan. Workload bootstrap is cloud-init + managed identity.
  identity {
    type         = "UserAssigned"
    identity_ids = [var.guest_identity_id]
  }
  custom_data = var.bootstrap_cloud_init_b64

  admin_ssh_key {''')
    (dst/'main.tf').write_text(s)
    v=(src/'variables.tf').read_text();start=v.index('variable "ssh_source_cidr"');end=v.index('variable "expires_at"',start);v=v[:start]+v[end:]
    v+='''
variable "guest_identity_id" {
  type        = string
  description = "Only the owner-precreated data-plane-only guest identity."
  validation {
    condition     = var.guest_identity_id == "/subscriptions/${var.subscription_id}/resourceGroups/rag-guard-code647/providers/Microsoft.ManagedIdentity/userAssignedIdentities/rag-guest-code647"
    error_message = "Exact dedicated guest identity required."
  }
}

variable "bootstrap_cloud_init_b64" {
  type        = string
  sensitive   = true
  description = "Reviewed nonsecret cloud-init transport only, not application source."
  validation {
    condition     = can(base64decode(var.bootstrap_cloud_init_b64)) && length(var.bootstrap_cloud_init_b64) < 87384
    error_message = "Valid bounded cloud-init data required."
  }
}
'''
    (dst/'variables.tf').write_text(v)
    shutil.copyfile(src/'.terraform.lock.hcl',dst/'.terraform.lock.hcl')
    (dst/'backend.tf').write_text('terraform {\n  backend "azurerm" {}\n}\n')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('destination');a=p.parse_args();adapt(pathlib.Path(a.source),pathlib.Path(a.destination))
