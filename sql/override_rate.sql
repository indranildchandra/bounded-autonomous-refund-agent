-- The override rate: every rep edit is a vote that the agent was wrong. Postgres syntax;
-- examples/override_rate.py runs this exact file on SQLite.
SELECT date_trunc('day', created_at)                       AS day,
       avg(CASE WHEN final_amount_paise <> proposed_amount_paise
                THEN 1.0 ELSE 0.0 END)                     AS override_rate
FROM   refund_proposals
WHERE  stage = 'suggest'
GROUP  BY 1 ORDER BY 1;
