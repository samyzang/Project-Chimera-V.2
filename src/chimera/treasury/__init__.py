"""Module 6b: treasury. Bank accounts, payees, standing transfer rules and transfers.

Autonomy is narrow by design: only same-entity transfers between the entity's
own human-verified accounts, under a human-approved standing rule, within its
caps, with amounts computed from settled bank data. Everything else (other
entities, owner draws, third parties, wires and instant payments, anything over
a cap, tax and payroll) is one PROPOSED transfer for a fresh human approval.
Transfers are never split or re-timed to fit a cap or threshold.
"""
