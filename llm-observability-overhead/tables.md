| Setup | added p50 ms | added p99 ms | added CPU ms/call | backend memory MB | outage: lost (of ~1,200) | outage window p99 ms | pause window p99 ms | kill: lost |
|---|---|---|---|---|---|---|---|---|
| phoenix-default | 6.38 | 2.88 | 3.06 | 468 | 3 [2, 3] | 36807.21 | 20065.95 | 0 [0, 1] |
| phoenix-batch | 0.89 | 0.5 | 0.99 | 453 | 1084 [1081, 1304] | 221.94 | 231.53 | 19 [15, 21] |
| langfuse | 0.68 | 1.95 | 0.89 | 2748 | 1390 [1276, 1414] | 216.85 | 225.97 | 4 [2, 103] |
| openlit | 2.18 | 12.36 | 2.83 | 1392 | 1077 [1060, 1096] | 314.0 | 241.61 | 29 [26, 31] |

Baselines (same venv): baseline@phoenix p50 205.38 / p99 217.5 ms (n=3), baseline@langfuse p50 204.91 / p99 224.71 ms (n=3), baseline@openlit p50 206.28 / p99 216.55 ms (n=3)
