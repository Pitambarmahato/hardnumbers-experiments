### Median requests/s, concurrency 10 (r = clean rerun, * = first run only)

| test | gil-1 | jit-1 | ft-1 | gil-4 | jit-4 |
|---|---|---|---|---|---|
| json | 18,157 | 19,566r | 17,516 | 41,861* | 47,511r |
| validate | 12,474 | 16,440 | 13,138 | 43,556* | 44,135* |
| db | 7,800 | 9,771 | 7,203 | 15,483r | 16,654* |
| cpu-def | 617 | 1,165 | 1,368 | 3,021r | 3,348* |
| cpu-async | 1,115r | 1,201 | 539 | 3,417r | 3,547* |

### Median requests/s, concurrency 50 (r = clean rerun, * = first run only)

| test | gil-1 | jit-1 | ft-1 | gil-4 | jit-4 |
|---|---|---|---|---|---|
| json | 18,138 | 19,577r | 17,341 | 73,988r | 77,200* |
| validate | 13,303r | 16,422 | 13,456 | 51,334r | 63,983r |
| db | 9,028 | 10,401 | 8,427 | 21,456r | 23,652r |
| cpu-def | 823 | 1,094 | 1,321 | 2,180* | 3,680* |
| cpu-async | 962 | 983 | 959 | 2,573* | 3,930* |

### Median requests/s, concurrency 200 (r = clean rerun, * = first run only)

| test | gil-1 | jit-1 | ft-1 | gil-4 | jit-4 |
|---|---|---|---|---|---|
| json | 16,506 | 19,956 | 17,350 | 77,568* | 84,123* |
| validate | 12,593 | 16,084 | 12,095 | 48,032* | 64,114* |
| db | 8,602 | 9,214r | 7,876 | 23,001r | 21,502* |
| cpu-def | 977 | 1,195 | 1,400 | 2,334* | 3,548* |
| cpu-async | 968 | 1,325 | 965 | 2,554* | 3,870* |

### Ratios at concurrency 10 / 50 / 200

- H1 ft-1 / gil-1 cpu-def: 2.22 / 1.61 / 1.43
- H2 ft-1 / gil-1 cpu-async: 0.48 / 1.00 / 1.00
- H3 jit-1 / gil-1 cpu-def: 1.89 / 1.33 / 1.22
- H3 jit-1 / gil-1 cpu-async: 1.08 / 1.02 / 1.37
- H4 jit-1 / gil-1 json: 1.08 / 1.08 / 1.21
- H4 jit-1 / gil-1 validate: 1.32 / 1.23 / 1.28
- H4 jit-1 / gil-1 db: 1.25 / 1.15 / 1.07
- H5 gil-4 / ft-1 cpu-def: 2.21 / 1.65 / 1.67
- H6 ft-1 / gil-1 json: 0.96 / 0.96 / 1.05
- jit-4 / gil-4 cpu-def: 1.11 / 1.69 / 1.52
- jit-4 / gil-4 validate: 1.01 / 1.25 / 1.33

### Median p99 ms, concurrency 50

| test | gil-1 | jit-1 | ft-1 | gil-4 | jit-4 |
|---|---|---|---|---|---|
| json | 5.5 | 5.0 | 5.6 | 2.2 | 2.0 |
| validate | 8.5 | 6.0 | 7.2 | 3.5 | 2.9 |
| db | 11.8 | 8.1 | 9.2 | 17.1 | 19.8 |
| cpu-def | 96.9 | 66.8 | 93.6 | 67.1 | 38.1 |
| cpu-async | 104.4 | 98.2 | 100.8 | 58.3 | 49.4 |

### Median memory MiB, concurrency 50

| test | gil-1 | jit-1 | ft-1 | gil-4 | jit-4 |
|---|---|---|---|---|---|
| json | 48 | 57 | 76 | 228 | 225 |
| validate | 48 | 55 | 76 | 228 | 236 |
| db | 49 | 56 | 77 | 227 | 230 |
| cpu-def | 55 | 64 | 268 | 224 | 264 |
| cpu-async | 56 | 65 | 263 | 230 | 269 |

### Groups with spread (cv) over 10%

