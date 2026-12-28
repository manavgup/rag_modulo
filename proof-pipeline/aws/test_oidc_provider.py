"""Fixture-only shared account-global prerequisite tests; no AWS API calls."""
import unittest
from oidc_provider import ensure, desired, digest, HOST, TAGS

ACCOUNT="123456789012"

class Fake:
    def __init__(self, existing=None, account=ACCOUNT, root=False):
        self.existing=existing
        self.account=account
        self.root=root
        self.calls=[]

    def __call__(self,*args,**kwargs):
        self.calls.append(args)
        if args[:2]==("sts","get-caller-identity"):
            return {"Account":self.account,"Arn":"arn:aws:iam::"+self.account+(":root" if self.root else ":user/owner")}
        if args[:2]==("iam","get-open-id-connect-provider"):
            return self.existing
        if args[:2]==("iam","create-open-id-connect-provider"):
            self.existing={"Url":HOST,"ClientIDList":["sts.amazonaws.com"],"Tags":TAGS}
            return {"OpenIDConnectProviderArn":desired(ACCOUNT)["arn"]}
        raise AssertionError(args)

class TestOIDCProvider(unittest.TestCase):
    def test_existing_shared_unchanged_on_repeat(self):
        f=Fake({"Url":HOST,"ClientIDList":["sts.amazonaws.com","other-app"],"Tags":[{"Key":"Owner","Value":"other"}]})
        for _ in range(2):
            self.assertEqual(ensure(f,ACCOUNT,execute=True)["status"],"PRESENT_UNCHANGED")
        self.assertFalse(any("create-open-id-connect-provider" in x or "delete-open-id-connect-provider" in x for x in f.calls))
    def test_absence_preview_no_write_then_exact_create(self):
        f=Fake();preview=ensure(f,ACCOUNT)
        self.assertEqual(preview["status"],"MISSING_PREVIEW_ONLY")
        with self.assertRaises(ValueError):ensure(f,ACCOUNT,approval="wrong",execute=True)
        result=ensure(f,ACCOUNT,approval="APPROVED GITHUB OIDC CREATE "+digest(desired(ACCOUNT)),execute=True)
        self.assertTrue(result["created_by_this_invocation"])
        self.assertFalse(ensure(f,ACCOUNT,execute=True)["created_by_this_invocation"])
        self.assertEqual(sum("create-open-id-connect-provider" in x for x in f.calls),1)
    def test_bad_existing_does_not_modify(self):
        f=Fake({"Url":HOST,"ClientIDList":["other-app"]})
        with self.assertRaises(ValueError):ensure(f,ACCOUNT,execute=True)
        self.assertEqual(len(f.calls),2)
    def test_wrong_account_and_root_refused(self):
        for f in (Fake(account="987654321000"),Fake(root=True)):
            with self.assertRaises(ValueError):ensure(f,ACCOUNT,execute=True)
            self.assertEqual(len(f.calls),1)
if __name__=="__main__":unittest.main()
