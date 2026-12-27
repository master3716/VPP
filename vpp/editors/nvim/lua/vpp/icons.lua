-- Icons for .vpp files and their lockfiles, for mini.icons (LazyVim has it) and nvim-web-devicons. They need a Nerd Font.
local M = {}
local script, lock, purple = "󰬝", "󰌾", "#a877ff"

M.mini = {
  extension = { vpp = { glyph = script, hl = "VppIcon" }, ["vpp.lock"] = { glyph = lock, hl = "VppIcon" } },
  filetype = { vpp = { glyph = script, hl = "VppIcon" } },
}
M.devicons = {
  vpp = { icon = script, color = purple, cterm_color = "141", name = "Vpp" },
  ["vpp.lock"] = { icon = lock, color = purple, cterm_color = "141", name = "VppLock" },
}

function M.color()
  vim.api.nvim_set_hl(0, "VppIcon", { fg = purple, ctermfg = 141, default = true })
end

-- Adds the icons to the icon plugin that is there, if one is loaded.
function M.add()
  local mini = rawget(_G, "MiniIcons")
  local devicons = package.loaded["nvim-web-devicons"]
  if mini then
    if (mini.config.extension or {}).vpp == nil then -- your own choice stays
      mini.setup(vim.tbl_deep_extend("keep", mini.config, M.mini))
    end
  elseif devicons and devicons.set_icon then
    devicons.set_icon(M.devicons)
  end
end

return M
