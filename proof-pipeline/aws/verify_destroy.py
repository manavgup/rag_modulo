"""Validate cleanup plan against exact disposable run; no raw plan logs."""
import json
import sys
from verify_plan import EXPECTED, RUN, require

READS = {"data.aws_ami.ubuntu": "aws_ami", "data.aws_caller_identity.current": "aws_caller_identity"}

def validate(plan, expiry):
    require(plan.get("errored") is False, "Errored destroy plan")
    rows=plan.get("resource_changes")
    # Terraform may omit resource_changes entirely for an empty plan.
    if rows is None:rows=[]
    require(isinstance(rows,list) and len({x["address"] for x in rows})==len(rows),
            "Invalid or duplicate destroy plan addresses")
    tags={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":RUN,
          "ExpiresAt":expiry,"ManagedBy":"terraform"}
    deleting=False
    for row in rows:
        addr=row["address"];change=row["change"];actions=change["actions"]
        if row["mode"]=="data":
            require(addr in READS and row["type"]==READS[addr] and actions in (["read"],["no-op"]),
                    "Unexpected destroy data source")
            continue
        require(row["mode"]=="managed" and addr in EXPECTED and row["type"]==EXPECTED[addr]
                and actions in (["delete"],["no-op"]), "Unexpected destroy operation")
        if actions==["no-op"]:
            # A managed resource still present after a destroy plan is not
            # affirmative proof that the disposable target would be deleted.
            require(change.get("before") is None and change.get("after") is None,
                    "Destroy plan retains managed resource")
            continue
        deleting=True
        before=change["before"]
        require(change.get("after") is None,"Destroy must remove approved resource")
        if addr not in {"aws_route.internet","aws_route_table_association.test","aws_scheduler_schedule.expiry"}:
            observed=before.get("tags_all",before.get("tags",{}))
            require(all(observed.get(k)==v for k,v in tags.items()),"Destroy resource tags drift")
        if addr=="aws_scheduler_schedule.expiry":
            require(before["group_name"]=="rag-test-code647aws" and before["name"]=="terminate-instance",
                    "Unexpected native expiry schedule")
    require(not deleting or plan.get("applyable") is True, "Destroy operation not applyable")
    return deleting

if __name__=="__main__":
    try:
        with open(sys.argv[1]) as stream: deleting=validate(json.load(stream),sys.argv[2])
    except (ValueError,KeyError,TypeError,OSError,IndexError):
        raise SystemExit("Unsafe destroy plan; stop and independent cleanup") from None
    print("DELETE" if deleting else "ALREADY_EMPTY")
