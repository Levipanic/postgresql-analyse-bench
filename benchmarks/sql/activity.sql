\set account_id random(1, 100000 * :scale)
\set change random(-100, 100)
UPDATE pgbench_accounts SET abalance = abalance + :change WHERE aid = :account_id;
