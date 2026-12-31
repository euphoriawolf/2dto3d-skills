# 2dto3D skills

Free agent skills from [2dto3D](https://2dto3d.app). Your AI agent makes a realistic 3D model
(GLB) of a product from its photos, in your own Blender, at the real size of the product. Then
2dto3D hosts the model free, with a 3D viewer, a share link, AR and an embed code.

| Skill | What it does |
|---|---|
| `photo-to-model` | Builds a product from photos in headless Blender, or draws an exact part from dimensions with CAD code. Checks each side against the photos, asks a second agent for a review, and exports a GLB in metres (a part also as STEP and STL). |
| `2dto3d` | Uses the 2dto3D MCP server: host a GLB, share it, show it in AR, or order a model from the 2dto3D agent. |

## Requirements

- For a product from photos: Blender 5.1 or later, and Python 3 with Pillow, numpy, SciPy and scikit-image.
- For a part with exact dimensions: Python 3 with build123d. Blender is optional.
- [uv](https://docs.astral.sh/uv/) can supply the Python packages.
- An AI agent that can run shell commands: Claude Code, Codex or Cursor.
- For hosting: the 2dto3D MCP server, `https://mcp.2dto3d.app/mcp`. Setup: https://2dto3d.app/mcp

## Install

**Claude Code** (installs both skills and connects the 2dto3D MCP server)

```
/plugin marketplace add euphoriawolf/2dto3d-skills
/plugin install 2dto3d@2dto3d-skills
```

**Codex**

Copy `skills/photo-to-model` and `skills/2dto3d` into `~/.codex/skills/`.

**Other agents**

Give the agent this URL: https://2dto3d.app/skills/photo-to-model/SKILL.md

## Use

Give your agent a product photo and one real dimension. For example:

> Make a 3D model of this shoe. It is 29 cm long. Host it on 2dto3D.

The agent builds the model, checks the renders, and gives you the viewer, AR and embed links. A
detailed product takes up to an hour.

## Build in our cloud

The 2dto3D agent can also build the model on our computers. It costs $5 to $9 a model, because we
pay for the computer and the AI. You get the price before the build starts. See
https://2dto3d.app/pricing.

## Privacy

The `2dto3d` MCP server (`https://mcp.2dto3d.app/mcp`) is run by 2dto3D. Privacy policy:
https://2dto3d.app/privacy. The `photo-to-model` skill runs on your own computer and sends
nothing to 2dto3D unless you host a model.

## Licence

MIT. See `LICENSE`.
