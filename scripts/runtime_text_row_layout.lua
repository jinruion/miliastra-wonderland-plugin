-- Block glyph metrics measured in the Windows software preview.
local function layoutTextRow(control, row, cellX, cellY, width, height)
    -- Snap shared grid boundaries to pixels, including rows that span a fractional
    -- number of display pixels. Keep the entire block centred as a unit.
    local x, y = row.x * cellX, row.y * cellY
    local left, top = width / 2, height / 2
    if cellX >= 1 and cellY >= 1 then
        local x0, y0 = math.floor(x + 0.5), math.floor(y + 0.5)
        cellX = (math.floor((row.x + row.width) * cellX + 0.5) - x0) / row.width
        cellY = math.floor((row.y + 1) * cellY + 0.5) - y0
        x, y = x0, y0
        left, top = math.floor(left + 0.5), math.floor(top + 0.5)
    end
    local compact = row.fontSize == 28
    local advance = MOUNT.glyph_advance or (compact and 20 or 23)
    local sx, sy = cellX / advance, cellY / (compact and 32 or 34)
    local px = x - left
    local py = top - y + (compact and 10 or 11) * sy
    control:SetAnchorMin(0.5, 0.5)
    control:SetAnchorMax(0.5, 0.5)
    control:SetPivot(0, 1)
    control:SetSizeDelta(row.width * math.max(23, advance) + 6, 54)
    control:SetLocalScale(sx, sy, 1)
    control:SetAnchoredPosition(px, py)
    control.horizontalAlignment = Enum.TextHorizontalAlignment.Left
    control.verticalAlignment = Enum.TextVerticalAlignment.Top
    control.fontSize = row.fontSize
    control.adaptiveFontSize = false
    control.enableOutline = false
    control.fontColor = Color.FromRGBA(255, 255, 255, 255)
    control.bgColor = Color.FromRGBA(0, 0, 0, 0)
    control.text = row.text
    return px, py
end
