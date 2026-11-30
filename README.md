# 2dto3D skills

Free agent skills from [2dto3D](https://2dto3d.app). Your AI agent makes a realistic 3D model
(GLB) of a product from its photos, in your own Blender, at the real size of the product. Then
2dto3D hosts the model free, with a 3D viewer, a share link, AR and an embed code.

| Skill | What it does |
|---|---|
| `photo-to-model` | Builds the model in headless Blender from product photos, checks it with a fixed render harness, and exports a GLB in metres. |
| `2dto3d` | Uses the 2dto3D MCP server: host a GLB, share it, show it in AR, or make a 2dto3D Pro model. |

## Requirements

- Blender 5.1 or later.
- Python 3 with Pillow and numpy.
- An AI agent that can run shell commands: Claude Code, Codex or Cursor.
- For hosting: the 2dto3D MCP server, `https://mcp.2dto3d.app/mcp`. Setup: https://2dto3d.app/mcp

## Install

**Claude Code**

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

The agent builds the model, checks the renders, and gives you the viewer, AR and embed links.

## 2dto3D Pro

Soft products with deep folds, and products that need every side to be real, are better with
2dto3D Pro. Pro makes the most realistic model from the photos in about 5 minutes, for $2 a
model. See https://2dto3d.app/pricing.

## Licence

MIT. See `LICENSE`.
