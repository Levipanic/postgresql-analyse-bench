\set account_id random(1, 100000 * :scale)
SELECT aid, abalance FROM pgbench_accounts WHERE aid BETWEEN :account_id AND :account_id + 99;
