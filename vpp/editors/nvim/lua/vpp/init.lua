-- V++ for Neovim: starts the language server and adds commands.
local M = { config = { command = nil, completion = true } }

function M.setup(options)
  M.config = vim.tbl_extend("force", M.config, options or {})
end

-- The command that runs V++, as a list.
local function command()
  local c = M.config.command or vim.g.vpp_command or "vpp"
  return type(c) == "table" and vim.deepcopy(c) or { c }
end

-- blink.cmp (LazyVim has it) and nvim-cmp show the suggestions themselves. A second menu would get in their way.
local function other_menu()
  local ok, lazy = pcall(require, "lazy.core.config")
  for name, file in pairs({ ["blink.cmp"] = "lua/blink/cmp/init.lua", ["nvim-cmp"] = "lua/cmp/init.lua" }) do
    if (ok and lazy.plugins[name]) or #vim.api.nvim_get_runtime_file(file, false) > 0 then
      return true
    end
  end
  return false
end

function M.start()
  local cmd = command()
  if vim.fn.executable(cmd[1]) == 0 then
    vim.notify_once("V++ is not installed, so there is no help while you type. Install it, or set vim.g.vpp_command.", vim.log.levels.WARN)
    return
  end
  local file = vim.api.nvim_buf_get_name(0)
  vim.lsp.start({
    name = "vpp",
    cmd = vim.list_extend(cmd, { "lsp" }),
    root_dir = file ~= "" and vim.fs.dirname(file) or vim.fn.getcwd(),
    on_attach = function(client, buffer)
      if M.config.completion and vim.lsp.completion and not other_menu() then -- Neovim 0.11 and newer
        vim.lsp.completion.enable(true, client.id, buffer, { autotrigger = true })
      end
    end,
  })
end

-- Runs vpp on this script in a terminal below.
function M.run(what)
  vim.cmd("silent update")
  local cmd = vim.list_extend(command(), { what, vim.api.nvim_buf_get_name(0) })
  vim.cmd("botright 15new")
  if vim.fn.has("nvim-0.11") == 1 then
    vim.fn.jobstart(cmd, { term = true })
  else
    vim.fn.termopen(cmd)
  end
  vim.cmd("startinsert")
end

return M
