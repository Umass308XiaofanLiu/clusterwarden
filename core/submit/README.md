# Submit tool (planned)

This folder is reserved for the second part of ClusterWarden: one program through which every agent places, splits and
submits jobs on the connected Slurm machines. It is **not part of this version**; there is no code here yet.

Planned scope:

- a plan step that chooses the machine from the free cores and memory the board already measures, and splits a job array over
  several machines;
- a submit step that runs checks before anything reaches Slurm (inputs exist, the code revision is the expected one, the
  resources are plausible) and records every submission; a refusal names the reason and gives a template of the correct request;
- stage plans: the steps of a longer study and what each step waits for;
- rights by role: which agent may submit what, with time-limited grants that only a human can give.
