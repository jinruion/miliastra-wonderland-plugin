local function center(template, name)
    local control = assert(game.InstantiateClientUIControl(template, script.object))
    control.name = name
    control:SetAnchorMin(0.5, 0.5)
    control:SetAnchorMax(0.5, 0.5)
    control:SetPivot(0.5, 0.5)
    control:SetSizeDelta(320, 84)
    control:SetAnchoredPosition(0, 0)
    control:SetActive(true)
    control:SetVisible(true)
    return control
end

function OnStart()
    script.object.showCursor = true
    local lamp = center(UI.Label, "Lamp")
    lamp.horizontalAlignment = Enum.TextHorizontalAlignment.Middle
    lamp.verticalAlignment = Enum.TextVerticalAlignment.Middle
    lamp.fontSize = 32
    local lit = false
    local function draw()
        lamp.text = lit and "熄灭航灯" or "点亮航灯"
        lamp.bgColor = lit and Color(255, 204, 94, 255) or Color(25, 57, 85, 255)
        lamp.fontColor = lit and Color(25, 57, 85, 255) or Color(255, 245, 214, 255)
    end
    draw()
    local hit = center(UI.Hit, "Switch")
    hit.raycastTarget = true
    hit:AddCursorEventListener(Enum.CursorEventType.CursorClick, function()
        lit = not lit
        draw()
    end)
end
