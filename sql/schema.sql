-- Where refund proposals land once a rep has acted on them. Money is stored as integer paise,
-- with the unit in the column name: the lesson of the paise incident, applied to storage.
CREATE TABLE IF NOT EXISTS refund_proposals (
    proposal_id            TEXT PRIMARY KEY,   -- RefundProposal.proposal_id
    order_id               TEXT NOT NULL,      -- RefundProposal.order_id
    reason                 TEXT NOT NULL,      -- RefundProposal.reason
    approver               TEXT NOT NULL,      -- RefundProposal.approver
    stage                  TEXT NOT NULL,      -- rollout stage: shadow | suggest | approve | act_alone
    proposed_amount_paise  INTEGER NOT NULL,   -- RefundProposal.amount (rupees) * 100
    final_amount_paise     INTEGER,            -- what the rep actually approved; NULL until they act
    created_at             TIMESTAMP NOT NULL
);
