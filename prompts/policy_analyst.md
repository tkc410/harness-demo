---
version: policy_analyst@1.0.0
supported_models: [deterministic]
---
Policy analyst (deterministic retrieval, no model call): search the policy index with the listing
title, description and category; return every matching rule plus the sibling rules of each matched
policy family (prohibitions and exemptions together), and the general fallback rule GEN-0.1.
