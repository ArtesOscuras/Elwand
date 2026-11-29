# Skills

Each skill lives in a category folder:

```
skills/
  web/
    web-surface/
      SKILL.md        <- the skill (optional frontmatter + markdown body)
      (extra files are allowed and can be read by the agent)
  active-directory/
    ad-enum.md        <- a flat skill file also works
```

Optional frontmatter:

```markdown
---
name: web-surface
description: One line shown in the Skills view and the prompt.
---
```

Skills are **disabled by default**: enable the ones you want from the
**Skills** view (the state is stored in `settings.json`). Only enabled skills
are added to the system prompt.

An optional `_category.md` in the category folder can set the display name
and the order:

```markdown
---
name: Web
order: 1
---
```

Enabled/disabled state is stored in `settings.json` (`skills` key) and is
managed from the **Skills** view; nothing is injected until a skill is enabled.
