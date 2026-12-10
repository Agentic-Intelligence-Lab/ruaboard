# Robot-Use Agent Dashboard (RUABoard)

**RUABoard** is a visual inspection dashboard and zero-boilerplate logger for **Robot-Use Agents (RUA)**, built directly on top of [TensorBoard](https://github.com/tensorflow/tensorboard). 

<img alt="RUABoard Studio and Scalars in action" src="https://raw.githubusercontent.com/Agentic-Intelligence-Lab/ruaboard/master/assets/demo.gif" width="100%" />

## Quick Start

RUABoard requires **Python 3.10 or newer**. Install it in a dedicated virtual
environment: this distribution includes its customized `tensorboard` Python
package, so installing upstream `tensorboard` or `tb-nightly` in the same
environment can overwrite its files. TensorFlow, PyTorch, Node.js, and Bazel are
not required; the dashboard assets and generated Protobuf modules are bundled.

Install from [PyPI](https://pypi.org/project/ruaboard/):

```bash
pip install ruaboard
```

To upgrade an existing installation, run `pip install --upgrade ruaboard`.

Log episodes in Python with `SummaryWriter`, using the same familiar pattern as TensorBoard. At each step, pass the raw `observation`, `model_response`, and `execution` output directly to `writer.add_rua_step()`. Then, RUABoard will automatically parse visual streams, model reasoning, actions, execution feedback, and scalar metrics:

```python
from ruaboard import SummaryWriter

with SummaryWriter("runs/exp_01/episode_001", task="Stack the three bowls together.") as writer:
    for step in range(1, max_steps + 1):
        obs = get_observation()

        with writer.time_model():
            model_response = client.chat.completions.create(...)

        with writer.time_exec():
            exec_result = execute_action(model_response)

        writer.add_rua_step(
            step,                           # int (optional; auto-increments if omitted)
            observation=obs,                # Gym obs dict, {view: img} dict, image list, or single image
            model_response=model_response,  # OpenAI / Anthropic / Gemini response, message dict, or Markdown str
            execution=exec_result,          # tool message, feedback str/dict, Exception, or env.step() tuple
        )

    writer.add_episode_result(success=True)
```

Start the dashboard server and open `http://localhost:6006` in your browser to monitor live runs or inspect recorded trajectories:

```bash
ruaboard --logdir runs --port 6006
```

`python -m ruaboard --logdir runs --port 6006` is equivalent. Both entry points
work from any directory after installation.

## Supported Input Formats

`writer.add_rua_step()` accepts native objects from common LLM SDKs, simulation environments, and robot controllers without manual unpacking:

| Argument | Accepted Native Types | Recommended Explicit Schema |
| :--- | :--- | :--- |
| `observation` | Single image (`ndarray` / `Tensor` / `PIL` / path), list of up to 6 images, flat `{view: img}` dict, or nested Gym `{"cameras": ...}` dict | `{"rgb": {"left_wrist": ..., "egocentric": ..., "right_wrist": ...}, "aux": {...}}` |
| `model_response` | OpenAI (`ChatCompletion` / `Responses`), Anthropic (`Message`), Gemini (`GenerateContentResponse`), assistant message dict, or Markdown `str` (`<think>` + fenced code) | `{"model": "...", "reasoning": "...", "action_name": "...", "action_args": {...}, "code": "..."}` |
| `execution` | Tool feedback message (OpenAI `role="tool"`, Anthropic `tool_result`, MCP `CallToolResult`), Gym `env.step()` tuple, `(ok, msg)` tuple, `CompletedProcess`, `Exception`, `str`, `bool`, or any custom controller `dict` | `{"ok": True, "output": "...", "error": None}` *(optional `"reward": 1.0`)* |

For Code-as-Policies loops that run `exec(code)` directly without returning a result object, enable automatic `stdout`/`stderr` and exception capture on `time_exec()`:

```python
with writer.time_exec(capture_output=True, suppress_errors=True) as exec_result:
    exec(code, env_scope)
```


## Usage Examples
We provide usage examples of RUABoard for representative RUA projects:
- [RUABoard for CleanRUA]()
- [RUABoard for Fast-RUA]()
- [RUABoard for uni-robot-agent]()

## Releasing to PyPI (maintainers)

Set the next version in `ruaboard/__init__.py`, then run from this repository:

```bash
python -m pip install build twine
python scripts/release.py             # Build and test; no upload
python scripts/release.py --publish   # Build, test, upload, and verify PyPI hashes
```

The command builds a wheel from the source archive, installs it in a temporary
virtual environment, and runs the installation tests outside the checkout.
Only the two freshly built artifacts are copied to `dist/` and uploaded; old
artifacts in that directory are never uploaded. Use `--output-dir PATH` to save
artifacts elsewhere. A failed build or test stops publication. An existing PyPI
version is rejected before building; choose a new version for each release.

For uploads, configure `TWINE_USERNAME=__token__` and `TWINE_PASSWORD`, or use
`~/.pypirc` (keep its file permissions at `600`):

```ini
[pypi]
username = __token__
password = <your PyPI API token>
```

The tool uses the `pypi` repository configuration so credentials in `~/.pypirc`
are picked up correctly. It does not commit changes, create tags, or push Git.

## Cite Us

If you use RUABoard in your research, please cite us via:

```bibtex
@misc{ruaboard2026yuan,
  title        = {RUABoard: Visual Inspection Dashboard for Robot-Use Agents},
  author       = {Mingqi Yuan, Yuanbo Yang, Jiayu Chen},
  year         = {2026},
  howpublished = {\url{https://github.com/Agentic-Intelligence-Lab/ruaboard}},
}
```

## Acknowledgements & License

RUABoard is built on [TensorBoard](https://github.com/tensorflow/tensorboard) without removing upstream TensorBoard code, and is distributed under the [Apache License 2.0](LICENSE).
