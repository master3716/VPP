for _, what in ipairs({ "run", "build", "check", "explain", "review" }) do
  vim.api.nvim_create_user_command("Vpp" .. what:sub(1, 1):upper() .. what:sub(2), function()
    require("vpp").run(what)
  end, { desc = "vpp " .. what .. " for this script" })
end

local icons = require("vpp.icons")
icons.color()
local group = vim.api.nvim_create_augroup("vpp", {})
vim.api.nvim_create_autocmd("ColorScheme", { group = group, callback = icons.color })
if vim.v.vim_did_enter == 1 then
  icons.add()
else
  vim.api.nvim_create_autocmd("VimEnter", { group = group, callback = icons.add })
end
