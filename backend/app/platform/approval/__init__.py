"""Approval kernel — maker-checker for consequential actions (epic E07, PLT-16 slice 1).

Authorisation answers *may this person do this?* It cannot answer *may this action happen at all
until someone else has looked at it?* That second question is what an approval is, and this package
is the smallest honest answer to it:

* `policy.py` semantics live in `service.policy_for` — an action kind, a threshold, a currency, an
  effective date and the permission the checker must hold, all from tenant data;
* `service.request` records an ask, `service.decide` records the one decision;
* `service.require_approval` is the **gate**: the one call a consequential action makes before it
  moves money, and the reason a new module cannot quietly skip the control.

The database enforces the part that matters most — maker != checker, a decision recorded in the
decider's own name, and a decider who holds the policy's permission — because a control that lives
only in Python is a control a bug can remove.
"""
