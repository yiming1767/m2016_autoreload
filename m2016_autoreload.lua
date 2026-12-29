-- M2016「建构」开火后自动装填（独立提取版）
--
-- 来源与署名：
--   * 原始自动装填逻辑与环境查询：HalfSugar（半糖）的 HelldiversOptimization
--   * 提取来源框架与打包参考：HellBox（作者 07，MIT License）
--   * LuaJIT 字节码工具：Mike Pall（MIT License）
--   * 独立提取与修改：Tideworn
--
-- 本版修改：
--   1. 剥离 HellBox 的配置读写、HellBoxAlive、HellBoxFrame、readability 等运行时依赖
--   2. 默认仅对 M2016「建构」(equipment/wep_bolt_action_01) 生效，不启用 SG-8「制裁者」
--   3. 改为执行一次即自安装，不再由 HellBox 引导
--   4. 修复 LuaJIT 下给 function 挂字段导致启动崩溃的问题
--
-- License: MIT

local ENABLE_SG8 = false

do
    --context环境查询
    local env = {}

    function env.game()
        local machine = Boot and Boot.state_machine
        return machine and machine.current_state_name == "game" and machine.state or nil
    end

    function env.own_unit()
        local game = env.game()
        if not game or game.abort_mission or game.wants_exit or game.game_state == "game_over"
            or (game.text_chat and game.text_chat.active) then
            return nil
        end

        local chosen, count, fallback
        count = 0
        for _, player in ipairs(game.players or {}) do
            local go = player.player_go
            if go and go:exists() and go:owned() then
                count, fallback = count + 1, player
                if player.pad_number == 0 then
                    if chosen then return nil end
                    chosen = player
                end
            end
        end

        chosen = chosen or (count == 1 and fallback)
        if not chosen or chosen.is_respawning or chosen.player_go:get("has_extracted") then
            return nil
        end

        local unit = chosen.player_go:get("avatar_unit")
        return unit and Unit.alive(unit) and unit or nil
    end

    function env.state(unit, name)
        return unit and EntityAux.state_master(unit, name)
    end

    function env.weapon(unit, character)
        local inventory = env.state(unit, "inventory")
        local weapon = character and character.current_weapon
        if not weapon or not Unit.alive(weapon) or not inventory
            or inventory.current_weapon ~= weapon then
            return nil
        end

        local equipment = env.state(weapon, "equipment")
        if not equipment or equipment.wielder ~= unit or equipment.wielded ~= true then
            return nil
        end

        local weapon_state = EntityAux.state_master_interface(weapon, "weapon")
        return weapon, weapon_state
    end

    function env.alive(unit)
        local health = unit and EntityAux.state(unit, "health")
        return health and health.is_dead == false
    end

    -- 自动装填核心逻辑
    local records = setmetatable({}, {__mode = "k"})

    local SINGLE_ROUND_WEAPONS = {
        ["equipment/wep_bolt_action_01"] = true, -- M2016建构
    }
    if ENABLE_SG8 then
        SINGLE_ROUND_WEAPONS["equipment/wep_shotgun_02"] = true -- SG-8制裁者
    end

    local normal = {
        CharacterStateSprint = true,
        CharacterStateCarry = true,
        CharacterStateIdle = true,
        CharacterStateWalk = true,
        CharacterStateAim = true,
        CharacterStateAimWalk = true,
        CharacterStateFire = true,
        CharacterStateWalkFire = true,
        CharacterStateAimFire = true,
        CharacterStateAimWalkFire = true,
        CharacterStateDownedIdle = true,
        CharacterStateDownedCrawl = true,
        CharacterStateDownedAim = true,
        CharacterStateDownedAimFire = true,
    }

    local function finite(value)
        return type(value) == "number"
            and value == value
            and value > -math.huge
            and value < math.huge
    end

    local function make_wrapper(native)
        return function(unit, ctx, dt, component)
            local character = type(ctx) == "table" and ctx.state or nil
            if type(character) ~= "table" then
                return native(unit, ctx, dt, component)
            end

            local input = character.input
            if type(input) ~= "table" then
                return native(unit, ctx, dt, component)
            end

            local weapon, state = env.weapon(unit, character)
            local current = character.current_state
            local name = current and current.name

            local supported = normal[name]
                or name == "CharacterStateReload"
                or name == "CharacterStateDownedReload"

            local eligible = unit == env.own_unit()
                and env.alive(unit)
                and not character.seated
                and weapon and Unit.alive(weapon) and state
                and SINGLE_ROUND_WEAPONS[Unit.get_data(weapon, "unit_path")] == true
                and state.attributes
                and state.attributes.add_single_rounds == true

            if not eligible then
                records[character] = nil
                return native(unit, ctx, dt, component)
            end

            local record = records[character]
            if not finite(state.rounds)
                or not finite(state.magazine_capacity)
                or not finite(state.num_mags) then
                records[character] = nil
                return native(unit, ctx, dt, component)
            end

            local game = env.game()
            if not record or record.weapon ~= weapon or record.game ~= game then
                record = {weapon = weapon, game = game}
                records[character] = record
            end

            local blocked = not supported
                or character.new_state
                or input.switch_weapon
                or input.interact
                or input.throw
                or input.dodge
                or input.melee
                or input.stratagems
                or input.map
                or (name == "CharacterStateCarry"
                    and (character.is_dropping
                        or character.carry_is_switching_weapon
                        or character.carry_is_map))
                or (name and name:find("Downed", 1, true) and input.interact_button == 1)

            local fill = finite(state.rounds)
                and finite(state.magazine_capacity)
                and finite(state.num_mags)
                and state.rounds < state.magazine_capacity
                and state.num_mags > 0

            local holding_fire = input.fire or input.fire_auto

            if blocked
                or not fill
                or not normal[name]
                or holding_fire
                or state.reloadable ~= true
                or state.is_reloading
                or state.reload_abort
                or (name == "CharacterStateCarry" and character.carry_is_reloading) then
                return native(unit, ctx, dt, component)
            end

            local fire, auto, reload = input.fire, input.fire_auto, input.reload
            input.fire, input.fire_auto, input.reload = false, false, true

            local ok, result = pcall(native, unit, ctx, dt, component)

            input.fire, input.fire_auto, input.reload = fire, auto, reload
            if not ok then error(result) end
            return result
        end
    end

    -- 能用就行的启动器
    local installed_wrapper = nil

    local function install()
        if type(CharacterStateMachine) ~= "table"
            or type(CharacterStateMachine.update) ~= "function" then
            return
        end

        local current = CharacterStateMachine.update
        if current == installed_wrapper then
            return
        end

        local wrapped = make_wrapper(current)
        installed_wrapper = wrapped
        CharacterStateMachine.update = wrapped
    end

    pcall(install)

    local world_wrapped = false

    if type(WorldManager) == "table" and type(WorldManager.update) == "function" and not world_wrapped then
        local original_world_update = WorldManager.update

        local world_wrapper = function(self, dt, a1, a2)
            pcall(install)
            return original_world_update(self, dt, a1, a2)
        end

        world_wrapped = true
        WorldManager.update = world_wrapper
    end
end