-- Runs once, when the compose postgres volume is first created.
-- The test suite migrates and empties this database on every run.
CREATE DATABASE piezario_test OWNER piezario;
