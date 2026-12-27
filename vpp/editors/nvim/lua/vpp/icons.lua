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

-- For setups without lazy.nvim: adds the icons to whatever is there once Neovim has started.
function M.add()
  local mini = rawget(_G, "MiniIcons")
  if mini then
    mini.config = vim.tbl_deep_extend("force", mini.config, M.mini)
  end
  local devicons = package.loaded["nvim-web-devicons"]
  if devicons and devicons.set_icon and not mini then
    devicons.set_icon(M.devicons)
  end
end

return M
