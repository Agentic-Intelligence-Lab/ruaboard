# Robot-Use Agent Dashboard (RUABoard)

**RUABoard** is a visual inspection dashboard and zero-boilerplate logger for **Robot-Use Agents (RUA)**, built directly on top of [TensorBoard](https://github.com/tensorflow/tensorboard). 

<img alt="RUABoard Studio and Scalars in action" src="assets/demo.gif" width="100%" />

## Quick Start

Clone the repository and install `ruaboard` from source:

```bash
git clone https://github.com/friedrichyuan/ruaboard.git
cd ruaboard
pip install -e .
```

Log episodes in Python with `SummaryWriter`, using the same familiar pattern as TensorBoard. At each step, pass the raw `observation`, `model_response`, and `execution` output directly to `writer.add_rua_step()`. Then, RUABoard will automatically parse visual streams, model reasoning, actions, execution feedback, and scalar metrics:

```python
from ruaboard import SummaryWriter

with SummaryWriter("runs/exp_01/episode_001", task="Stack the three bowls together.") as writer:
    for step in range(1, max_steps + 1):
        obs = get_observation()

        with writer.time_model():
            reply = client.chat.completions.create(...)

        with writer.time_exec():
            result = execute_action(reply)

        writer.add_rua_step(
            step,                  # int (optional; auto-increments if omitted)
            observation=obs,       # Gym obs dict, {view: img} dict, image list, or single image
            model_response=reply,  # OpenAI / Anthropic / Gemini response, message dict, or Markdown str
            execution=result,      # feedback str/dict, Exception, CompletedProcess, or env.step() tuple
        )

    writer.add_episode_result(success=True)
```

Start the dashboard server and open `http://localhost:6006` in your browser to monitor live runs or inspect recorded trajectories:

```bash
ruaboard --logdir runs --port 6006
```


## Usage Examples
We provide usage examples of RUABoard for representative RUA projects:
- [RUABoard for CleanRUA]()
- [RUABoard for FastRUA]()
- [RUABoard for uni-robot-agent]()

## Cite Us

If you use RUABoard in your research, please cite us via:

```bibtex
@misc{ruaboard2026yuan,
  title        = {RUABoard: Visual Inspection Dashboard for Robot-Use Agents},
  author       = {Mingqi Yuan, Yuanbo Yang, Hao Zhang, Jiayu Chen},
  year         = {2026},
  howpublished = {\url{https://github.com/friedrichyuan/ruaboard}},
}
```

## Acknowledgements & License

RUABoard is built on [TensorBoard](https://github.com/tensorflow/tensorboard) without removing upstream TensorBoard code, and is distributed under the [Apache License 2.0](LICENSE).
