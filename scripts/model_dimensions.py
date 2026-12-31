"""Compare independent local model sizes without granting collision or write evidence."""


def measured_bounds(box, dimensions=None):
    """Convert Blender's X/depth/height once, keeping both extrema relative to the pivot."""
    low, high = ([box[key][i] for i in (0, 2, 1)] for key in ('lo', 'hi'))
    size = [round(b - a, 6) for a, b in zip(low, high)]
    delta, axes, comparison = None, [], 'no_catalogue_size'
    if dimensions:
        delta = [round(a - b, 6) for a, b in zip(size, dimensions, strict=True)]
        axes = [axis for axis, difference in zip('XYZ', delta) if abs(difference) > .001]
        comparison = 'within_1mm'
        if axes:
            # Some meshes start above their pivot. Test this hypothesis without moving the mesh.
            including_origin = [max(b, 0) - min(a, 0) for a, b in zip(low, high)]
            matches = all(abs(round(a - b, 6)) <= .001 for a, b in zip(including_origin, dimensions))
            comparison = 'matches_including_origin' if matches else 'different'
    return {'min_m': low, 'max_m': high, 'size_m': size, 'up_axis': 'Y',
            'delta_from_catalogue_m': delta, 'conflict_axes': axes, 'comparison': comparison}
