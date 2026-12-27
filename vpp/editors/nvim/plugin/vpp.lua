for _, what in ipairs({ "run", "build", "check", "explain", "review" }) do
  vim.api.nvim_create_user_command("Vpp" .. what:sub(1, 1):upper() .. what:sub(2), function()
    require("vpp").run(what)
  end, { desc = "vpp " .. what .. " for this script" })
end
