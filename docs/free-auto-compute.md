# Automatic free compute (QALEA)

Public synthetic regression only, no IQM submission, real measurement ledger, paid GPU, paid fallback, publication or secret transfer. GitHub Actions runs Cloud controls on default-branch pushes and weekly Monday 02:17 MYT; one concurrent workflow. Ray and Covalent run in sequence in the same CPU runner, not a cross-provider cluster. Existing timeout is 20 minutes. GitHub-hosted standard public runner is the default.

InstaBox: verify the actual workspace is on Free, no paid overage or egress charges, and install/authorize the CI app for QALEA only. Set repository Actions variable QALEA_INSTABOX_FREE_CONFIRMED=true only after that verification. This routes the same checks to instabox-medium; no paid size or automatic failover. Remove the variable if the plan or authorization changes. Current account settings were not verified by this change.

CircleCI: confirm the actual organization is Free and exhausted credits block jobs. In Project Settings > Triggers / Project Setup create a weekly schedule for the default branch ccr-0e14cb69-rdcdjm, e.g. Sunday 19:17 UTC, with Boolean free_checks_confirmed=true, using the scheduling system actor where supported. The parameter remains false by default; only reviewed default-branch verification is admitted. A GitHub App schedule is configured in CircleCI, not YAML; this change does not create it. No automatic API dispatch or QPU calls. Disable trigger before changing plan.

Sources: https://circleci.com/docs/guides/orchestrate/scheduled-pipelines/ ; https://instabox.sh/docs/ci.md ; https://docs.github.com/en/actions/concepts/billing-and-usage
