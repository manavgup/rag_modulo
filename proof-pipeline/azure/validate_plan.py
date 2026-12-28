"""Offline saved-plan shape check for the proposed guest-identity extension."""
import hashlib,base64
from scope_contract import TARGET,GUARD,GUEST,REGION,check

WANTED={
 'azurerm_virtual_network.runner':'azurerm_virtual_network',
 'azurerm_subnet.runner':'azurerm_subnet',
 'azurerm_network_security_group.runner':'azurerm_network_security_group',
 'azurerm_public_ip.runner':'azurerm_public_ip',
 'azurerm_network_interface.runner':'azurerm_network_interface',
 'azurerm_network_interface_security_group_association.runner':'azurerm_network_interface_security_group_association',
 'azurerm_linux_virtual_machine.runner':'azurerm_linux_virtual_machine',
 'azurerm_dev_test_global_vm_shutdown_schedule.runner':'azurerm_dev_test_global_vm_shutdown_schedule',
}

def validate(plan,config,cloud_init_raw_sha):
    check(plan.get('applyable') is True and not plan.get('errored',False),'Plan not applyable')
    actual={}
    for row in plan['resource_changes']:
        if row['mode']=='data':
            check(row['address']=='data.azurerm_resource_group.runner' and row['change']['actions'] in (['read'],['no-op']),'Unexpected data source')
            continue
        name=row['address'];change=row['change']
        check(name in WANTED and row['type']==WANTED[name] and name not in actual and change['actions']==['create'] and change.get('before') is None,'Unexpected managed change')
        actual[name]=change['after']
    check(set(actual)==set(WANTED),'Unexpected number of managed resources')
    vm=actual['azurerm_linux_virtual_machine.runner']
    check(vm['name']==TARGET and vm['resource_group_name']==TARGET and vm['location']==REGION and vm['size']=='Standard_D16as_v5','Wrong VM scope/type')
    check(vm['disable_password_authentication'] is True and vm['secure_boot_enabled'] is True and vm['vtpm_enabled'] is True,'Wrong VM auth profile')
    wanted_id=f"/subscriptions/{config['subscription']}/resourceGroups/{GUARD}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{GUEST}"
    identity=vm['identity'];check(len(identity)==1 and identity[0]['type']=='UserAssigned' and identity[0]['identity_ids']==[wanted_id],'Unexpected guest identity')
    check(hashlib.sha256(base64.b64decode(vm['custom_data'],validate=True)).hexdigest()==cloud_init_raw_sha,'Cloud-init drift')
    disk=vm['os_disk'];check(len(disk)==1 and disk[0]['disk_size_gb']==150 and disk[0]['storage_account_type']=='StandardSSD_LRS' and disk[0]['name']==TARGET+'-os','Wrong disk')
    check(vm['source_image_reference']==[{'publisher':'Canonical','offer':'ubuntu-24_04-lts','sku':'server','version':config['image_version']}],'Wrong exact image')
    check(vm['tags']['run_id']=='code647' and vm['tags']['expires_at']==config['expires_at'],'Wrong proof lease tags')
    nsg=actual['azurerm_network_security_group.runner'];rules=nsg['security_rule']
    check(len(rules)==1,'Unexpected NSG rules')
    rule=rules[0]
    check(all(rule.get(k)==v for k,v in {'name':'deny-all-other-inbound','priority':4096,'direction':'Inbound','access':'Deny','protocol':'*','source_port_range':'*','destination_port_range':'*','source_address_prefix':'*','destination_address_prefix':'*'}.items()),'Public or incomplete ingress deny')
    for row in actual.values():
        if 'resource_group_name' in row:check(row['resource_group_name']==TARGET,'Resource outside disposable group')
        if 'location' in row:check(row['location']==REGION,'Unexpected region')
    sched=actual['azurerm_dev_test_global_vm_shutdown_schedule.runner'];check(sched['enabled'] is True and sched['timezone']=='UTC','Missing VM shutdown backstop')
    return sorted(actual)
