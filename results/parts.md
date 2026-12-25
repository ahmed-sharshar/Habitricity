# Change in accuracy without a part of the method, or with another evaluation setting

| Test | Claude [95% interval] | Qwen [95% interval] |
|---|---|---|
| All six parts below removed | -0.061 [-0.070, -0.051] | -0.052 [-0.061, -0.042] |
| One day per date, not 8 | -0.030 [-0.035, -0.024] | -0.023 [-0.028, -0.019] |
| No minimum spread | -0.010 [-0.013, -0.007] | -0.014 [-0.017, -0.011] |
| No duty cycle for cooking | -0.013 [-0.017, -0.009] | -0.014 [-0.018, -0.010] |
| Simpler AC and fans | -0.003 [-0.007, +0.003] | +0.001 [-0.004, +0.007] |
| No base load (3 datasets) | +0.001 [-0.003, +0.005] | +0.001 [-0.002, +0.004] |
| No local values (2 datasets) | -0.002 [-0.003, 0.000] | -0.002 [-0.003, 0.000] |
| No verifier | -0.002 [-0.004, 0.000] | -0.001 [-0.008, +0.006] |
| No repair | -0.003 [-0.007, 0.000] | +0.002 [-0.008, +0.012] |
| Up to 5 repairs, not 3 | not run | 0.000 [0.000, +0.001] |
| 5 dates per task, not 3 | +0.006 [+0.002, +0.009] | -0.001 [-0.003, +0.002] |
| 16 days per date, not 8 | +0.002 [+0.001, +0.003] | +0.001 [0.000, +0.002] |

| Plans that pass every check, in % | Claude | Qwen |
|---|---|---|
| First reply | 75.7 | 63.4 |
| After repair | 99.7 | 97.5 |
