"""Reproduce verified old teardown inventory shape (synthetic IDs only):
4 top-level resources, 2 exact published runbook children with no inherited tags.
No cloud calls. Unknown children/drift/residual role/delta fail closed.
"""
import copy,json,pathlib,tempfile,unittest,uuid
import pipeline as p
import scope_contract as s
import owner_bootstrap_plan as bp
import owner_retire as rr
from test_pipeline import cfg

class FakeRetire:
    def __init__(self,c):
        self.c=c;self.model=bp.model(c);self.calls=[];self.mutations=[];self.guard_present=True;self.stuck_role=False;self.content_drift=False;self.foreign=False;self.fail_definition_after=None;self.fail_group_once=False
        self.unrelated={'id':f"/subscriptions/{c['subscription']}/resourceGroups/existing/providers/Microsoft.Network/virtualNetworks/existing"}
        self.top=[p.storage(c),p.auto(c),*(p.guard(c)+f'/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{n}' for n in (s.DEPLOY,s.GUEST))]
        self.children=[p.auto(c)+'/runbooks/expiry-preflight',p.auto(c)+'/runbooks/expiry-cleanup']
        self.rows=[{'id':x,'tags':{'run_id':'code647','expires_at':c['expires_at']}} for x in self.top]+[{'id':x} for x in self.children]
        principals={s.DEPLOY:c['deploy_principal_id'],s.GUEST:c['guest_principal_id'],s.CLEANUP:c['cleanup_principal_id'],'OPTIONAL_EVIDENCE_READER':c.get('evidence_reader_principal_id')}
        self.defs={};self.assignments={}
        for i,(k,v) in enumerate(self.model['roles'].items()):
            ident=str(uuid.UUID(int=i+1));entry=self.model['entries'][k]
            self.defs[v['Name']]={'id':'/subscriptions/'+c['subscription']+'/providers/Microsoft.Authorization/roleDefinitions/'+ident,'roleName':v['Name'],'assignableScopes':v['AssignableScopes'],'permissions':[{a:v[b] for a,b in [('actions','Actions'),('notActions','NotActions'),('dataActions','DataActions'),('notDataActions','NotDataActions')]}]}
            # Target role assignments already removed with target RG. Other exact roles remain.
            self.assignments[ident]=[] if entry['scope']==p.scope(c) else [{'id':entry['scope']+'/providers/Microsoft.Authorization/roleAssignments/'+ident,'scope':entry['scope'],'principalId':principals[entry['principal']],'roleDefinitionId':self.defs[v['Name']]['id']}]
    def azj(self,*args):
        self.calls.append(args);c=self.c
        if args==('account','show'):return {'id':c['subscription'],'user':{'type':'user'}}
        if args[:2]==('group','exists'):return self.guard_present if args[args.index('--name')+1]==s.GUARD else False
        if args[:2]==('resource','list'):
            if '--resource-group' in args:return copy.deepcopy(self.rows if self.guard_present else [])
            return copy.deepcopy(([self.unrelated]+(self.rows if self.guard_present else [])) + ([{'id':self.unrelated['id']+'-extra'}] if self.foreign and not self.guard_present else []))
        if args[:2]==('rest','--method'):
            url=args[args.index('--url')+1];ident=url.split('https://management.azure.com')[-1].split('?')[0]
            if ident.endswith('/runbooks'):
                present={row['id'] for row in self.rows}
                return {'value':[{'id':x} for x in self.children if x in present]}
            return {'id':ident,'properties':{'state':'Published'}}
        if args[:3]==('role','definition','list'):
            n=args[args.index('--name')+1];return [copy.deepcopy(self.defs[n])] if n in self.defs else []
        if args[:3]==('role','assignment','list'):
            if '--role' not in args:return copy.deepcopy([row for records in self.assignments.values() for row in records])
            return copy.deepcopy(self.assignments[args[args.index('--role')+1]])
        raise AssertionError(args)
    def az(self,*args):
        self.calls.append(args)
        if args[:2]==('rest','--method'):
            mode='cleanup' if '/runbooks/expiry-cleanup/' in args[args.index('--url')+1] else 'preflight'
            return p.runbook(self.c,mode)+('altered' if self.content_drift else '')
        self.mutations.append(args)
        if args[:3]==('role','assignment','delete'):
            ident=args[args.index('--ids')+1]
            for k,v in self.assignments.items():self.assignments[k]=[x for x in v if x['id']!=ident]
        elif args[:3]==('role','definition','delete'):
            ident=args[args.index('--name')+1]
            if self.fail_definition_after is not None and len(self.defs)==self.fail_definition_after:
                self.fail_definition_after=None
                raise ValueError('Injected partial retirement interruption')
            if not self.stuck_role:
                for k,v in list(self.defs.items()):
                    if v['id'].endswith('/'+ident):del self.defs[k]
        elif args[:2]==('group','delete'):
            if self.fail_group_once:
                self.fail_group_once=False
                self.rows=[row for row in self.rows if row['id'] not in self.children[:1]]
                raise ValueError('Injected partial group retirement interruption')
            self.guard_present=False
        else:raise AssertionError(args)
        return ''

def prepare(d):
    c=cfg();baseline=pathlib.Path(d)/'subscription-before.private.json';r=FakeRetire(c);p.write(baseline,{'resource_ids':[r.unrelated['id'].lower()]});c['subscription_inventory_before_sha256']=p.sha(baseline.read_bytes());return c,r,baseline,'APPROVED RETIRE '+p.sha(p.canonical(c))+' EVIDENCE_EXPORTED'

class TestRetire(unittest.TestCase):
    def test_actual_inventory_shape_and_roles_absent(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertFalse(r.guard_present);self.assertFalse(r.defs);self.assertTrue(all(not v for v in r.assignments.values()))
            self.assertEqual(len([x for x in r.calls if x[:2]==('rest','--method')]),9)
    def test_unknown_child_refuses_before_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.rows.append({'id':p.auto(c)+'/runbooks/unapproved'})
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(r.mutations,[])
    def test_runbook_content_drift_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.content_drift=True
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(r.mutations,[])
    def test_top_level_tags_still_enforced(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);del r.rows[0]['tags']
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(r.mutations,[])
    def test_residual_role_prevents_guard_delete(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.stuck_role=True
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertTrue(r.guard_present)
    def test_subscription_delta_red_private_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.foreign=True
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertFalse(r.guard_present);self.assertTrue((pathlib.Path(d)/'subscription-delta.private.json').exists())
    def test_repeated_completed_retirement_no_mutations(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            count=len(r.mutations)
            rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(len(r.mutations),count)

    def test_resume_after_partial_role_and_group_retirement(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.fail_definition_after=len(r.defs)-1;r.fail_group_once=True
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertTrue(r.guard_present);self.assertTrue((b.parent/'retire-checkpoint.private.json').exists())
            self.assertEqual(len(r.defs),len(r.model['roles'])-1)
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertFalse(r.defs);self.assertTrue(r.guard_present)
            rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertFalse(r.guard_present);self.assertFalse(r.defs)

    def test_resume_unknown_inventory_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);r.fail_definition_after=len(r.defs)-1
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            count=len(r.mutations);r.rows.append({'id':p.auto(c)+'/runbooks/foreign'})
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(len(r.mutations),count)
    def test_forged_baseline_rejected_without_azure(self):
        with tempfile.TemporaryDirectory() as d:
            c,r,b,a=prepare(d);b.write_text('{"resource_ids":[]}')
            with self.assertRaises(ValueError):rr.retire(r,c,a,'EVIDENCE_EXPORTED',b,sleep=lambda _:None)
            self.assertEqual(r.calls,[])
if __name__=='__main__':unittest.main()
