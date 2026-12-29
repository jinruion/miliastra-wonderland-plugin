"""Versioned resource metadata with explicit provenance and dependency closure."""
from pathlib import Path
from unicodedata import normalize
import argparse,gzip,json,re
from authoring_io import schema,sha,read_json,resolve
from check_resource_sources import CHARACTER_TABLE, MODEL_GUIDES
from platform_profiles import selection,CATALOGUE
from platform_version import DEFAULT_VERSION


MODEL_SELECTIONS = ('native_verified', 'catalogue_listed', 'preview_only', 'whitebox_recipe')
MODEL_CANDIDATES = Path(__file__).with_name('scene-model-candidates.json')
RESOURCE_EVIDENCE = Path(__file__).with_name('resource-evidence.json')
PREVIEW_73 = Path(__file__).with_name('resource-preview-73.json')
PREVIEW_73_SHA256 = 'e1c425dac1c62ec9b6cf17917d1ff09d9c7bbd8ab3f2448a81ba3ff84bc669d5'
RESOURCE_EVIDENCE_SHA256 = '9d5321fcb86fd8f3ff2f98be06f3fb9e10cd44aab77bee6c4307d70e8afb316f'
MODEL_BOUNDS = Path(__file__).resolve().parents[1] / 'vendor/miliastra-crazyworld/data/measured_bounds_seed.json'
MEDIA_OBSERVATIONS = Path(__file__).with_name('media-resource-observations.json')
MEDIA_OBSERVATIONS_SHA256 = '430d3f111eaaee0fa7be9a3f9c5fb6862053308a468f983a1dc83bda8a327467'
# miliastra-2d-lua-skill digests: interface images (UI_ASSETS) and sound effects, read unchanged.
TWO_D_INDEX = Path(__file__).resolve().parents[1] / 'vendor' / 'miliastra-2d-lua-skill'
TWO_D_FILES = {'image': 'asset-digest.tsv.gz', 'sound': 'audio-digest.tsv.gz'}
# genshin-miliastra-mcp object catalogue: static scenery IDs, names and listed sizes, read unchanged.
LISTED_MODELS = Path(__file__).resolve().parents[1] / 'vendor' / 'genshin-miliastra-mcp-models' / 'asset-catalog.json'
LISTED_SOURCE = ('https://github.com/8itlab/genshin-miliastra-mcp/blob/70470757d6fcb319c5afec13b178c87f2d8d54b3/'
                 'src/scene/asset-catalog.json')
LISTED_GROUPS = ('建筑装饰', '自然景观', '建筑构件', '几何体')
# Icons are the V7.1 set; sounds come from a 2026-10-01 game configuration snapshot (7.1 release window).
TWO_D_SOURCE_VERSION = '7.1'


def supplementary_index(kind, inputs):
    raw = RESOURCE_EVIDENCE.read_bytes()
    digest = sha(raw)
    if digest != RESOURCE_EVIDENCE_SHA256:
        raise ValueError('Bundled resource evidence changed')
    inputs[str(RESOURCE_EVIDENCE)] = digest
    record = json.loads(raw)[kind]
    source = record['source']
    link_kind = 'tree' if 'samples_sha256' in source else 'blob'
    source.update(url=f"{source['repository']}/{link_kind}/{source['commit']}/{source['upstream_path']}",
                  path='scripts/resource-evidence.json', sha256=digest)
    return record


def component_icons(version, inputs):
    """A component-specific icon field is not a static image binding."""
    record = supplementary_index('icon', inputs)
    if version != record['source']['source_version']:
        return
    for row in record['rows']:
        yield {
            **row, 'type': 'icon', 'name': f"{row['category']}图标 {row['id']}",
            'requested_version': version, 'source_version': version, 'version': version,
            'applicability': 'field_binding_only', 'evidence': 'observed_component_icon',
            'native_write_evidence': 'none', 'mode': None, 'dimensions': None,
            'dependencies': None, 'host': 'not_checked', 'source': record['source'],
        }


def ui_effects(version, inputs):
    # UI/screen animations and scene effects have overlapping IDs. Never join the two.
    record = supplementary_index('ui_effect', inputs)
    for ident, scope, name, width, height, loop, seconds in record['rows']:
        yield {
            'type': 'ui_effect', 'id': ident, 'name': name, 'scope': scope,
            'category': {'ui': '界面动效', 'screen': '全屏动效'}[scope],
            'dimensions': [width, height], 'dimensions_unit': 'px', 'loop': loop,
            'reported_duration_s': seconds, 'requested_version': version,
            'source_version': None, 'version': None, 'applicability': 'unversioned_candidate',
            'evidence': 'third_party_index', 'native_write_evidence': 'none',
            'mode': None, 'dependencies': None, 'host': 'not_checked', 'source': record['source'],
        }


def enrich_media(rows, kind, version, inputs):
    """Enrich the bundled records before merging them with caller-provided catalogues."""
    if kind == 'image':
        record = supplementary_index(kind, inputs)
        icons = {r['id']: r for r in rows}
        if set(icons) != {entry[0] for entry in record['rows']}:
            raise ValueError('Icon advice and digest disagree on asset IDs')
        for ident, subject, anchor, rotate, repeat, review in record['rows']:
            icons[ident].update(subject=subject, layout_advice={
                'anchor': anchor, 'rotate': rotate, 'repeat': repeat, 'review_required': review,
                'source': record['source'],
            })
    elif kind == 'sound' and version == '7.3':
        record = supplementary_index(kind, inputs)
        previous = sorted([r['id'], r['name']] for r in rows)
        digest = sha(json.dumps(previous, ensure_ascii=False, separators=(',', ':')).encode())
        if len(previous) != record['previous_count'] or digest != record['previous_sha256']:
            raise ValueError('Recheck the 7.3 sound ID and name comparison')
        for row in rows:
            row['identity_evidence'] = record['source']
        for ident, action in record['extra_ids']:
            rows.append({
                'type': 'sound', 'id': ident, 'name': f'人物动作 · {action} · {ident}',
                'category': '人物动作', 'name_basis': 'generated_action_label',
                'version': version, 'source_version': version, 'requested_version': version,
                'applicability': 'id_for_requested_version', 'evidence': 'third_party_id',
                'mode': None, 'dimensions': None, 'dependencies': None,
                'native_write_evidence': 'none', 'host': 'not_checked', 'source': record['source'],
                'identity_evidence': record['source'],
            })


def media_observations(version, resource_type, inputs):
    """List attributed observations for discovery only."""
    raw = MEDIA_OBSERVATIONS.read_bytes()
    digest = sha(raw)
    if digest != MEDIA_OBSERVATIONS_SHA256:
        raise ValueError('Bundled media resource catalogue source changed')
    data = json.loads(raw)
    _, lineage, _, _ = selection(version)
    inputs[str(MEDIA_OBSERVATIONS)] = digest
    rows = []
    for batch in data['batches']:
        if batch['type'] != resource_type or batch['source']['source_version'] not in lineage:
            continue
        source = {**data['upstream'], **batch['source'], 'sha256': digest,
                  'path': 'scripts/media-resource-observations.json'}
        source_version = source['source_version']
        for ident, name, category, *observed in batch['rows']:
            row = {
                'type': resource_type, 'id': ident, 'name': name, 'category': category,
                'version': source_version, 'source_version': source_version, 'requested_version': version,
                'applicability': ('historical_observation' if source_version != version else
                                  'observation_for_requested_version'),
                'mode': None, 'dimensions': None, 'dependencies': None,
                'evidence': 'third_party_editor_observation',
                'native_write_evidence': 'none', 'host': 'not_checked', 'source': source,
            }
            if observed:
                row['reported_duration_s'] = observed[0]
            if len(observed) == 3:
                row['name_truncated'] = observed[1]
                row['source'] = {**source, 'frame_sha256': observed[2]}
            rows.append(row)
    # A caller's explicitly declared entry wins, then the closest observation in the lineage.
    return sorted(rows, key=lambda row: lineage.index(row['version']))


def two_d_index(version, resource_type, inputs):
    """Rows from the vendored miliastra-2d-lua-skill digests, for discovery only."""
    if resource_type not in TWO_D_FILES:
        return []
    _, lineage, _, _ = selection(version)
    if TWO_D_SOURCE_VERSION not in lineage:
        return []
    manifest = read_json(TWO_D_INDEX / 'SOURCE.json')
    name = TWO_D_FILES[resource_type]
    raw = (TWO_D_INDEX / name).read_bytes()
    digest = sha(raw)
    if digest != manifest['files'][name]['sha256']:
        raise ValueError('Bundled miliastra-2d-lua-skill index changed: ' + name)
    inputs[str(TWO_D_INDEX / name)] = digest
    source = {'repository': 'https://github.com/HarukaTea/miliastra-2d-lua-skill', 'source': manifest['source'],
              'upstream_path': manifest['files'][name]['upstream_path'], 'source_version': TWO_D_SOURCE_VERSION,
              'blob_sha': manifest['files'][name]['git_blob_sha1'],
              'version_basis': 'reported_icon_set' if resource_type == 'image' else 'configuration_snapshot_date',
              'sha256': digest, 'path': 'vendor/miliastra-2d-lua-skill/' + name}
    lines = gzip.decompress(raw).decode('utf-8').splitlines()
    header = lines[0].split('\t')
    rows = []
    for line in lines[1:]:
        cells = dict(zip(header, line.split('\t')))
        row = {'type': resource_type, 'version': TWO_D_SOURCE_VERSION, 'requested_version': version,
               'source_version': TWO_D_SOURCE_VERSION,
               'applicability': ('historical_observation' if TWO_D_SOURCE_VERSION != version else
                                 'observation_for_requested_version'),
               'mode': None, 'dimensions': None, 'dependencies': None, 'evidence': 'third_party_index',
               'native_write_evidence': 'none', 'host': 'not_checked', 'source': source}
        if resource_type == 'image':
            row.update(id=int(cells['assetID']), name=cells['desc'], category=cells['category'],
                       usage={key: cells[key] or None for key in
                              ('ui_role', 'usage_mode', 'tint', 'crop', 'aspect', 'layer')})
        else:
            row.update(id=int(cells['id']), name=cells['name'], category=cells['category'],
                       description=cells['short'], description_basis='ai_generated_listening_note')
            if cells['dur']:
                row['reported_duration_s'] = float(cells['dur'])
        rows.append(row)
    enrich_media(rows, resource_type, version, inputs)
    return rows


def model_row(row, directory, version, inputs, samples):
    schema(row, ('type', 'id', 'name', 'category', 'mode', 'dimensions', 'dependencies',
                 'source', 'selection', 'dimensions_source', 'model_id', 'origin', 'preview_url'),
           ('name', 'category', 'mode', 'source', 'selection'))
    selection = row['selection']
    ident = row.get('id')
    if selection not in MODEL_SELECTIONS or row['mode'] not in ('classic', 'beyond', 'both'):
        raise ValueError('Invalid model selection or mode')
    if any(not isinstance(row[key], str) or not row[key].strip() for key in ('name', 'category')):
        raise ValueError('Model name and category must be nonempty')
    if ident is not None and (type(ident) is not int or not 0 < ident <= 0xffffffff):
        raise ValueError('Invalid model template ID')
    if selection == 'native_verified' and (ident is None or row['mode'] == 'both'):
        raise ValueError('A native model sample is bound to one template ID and one observed mode')
    if 'model_id' in row and (type(row['model_id']) is not int or row['model_id'] <= 0):
        raise ValueError('Invalid model ID')
    source = row['source']
    schema(source, ('path', 'sha256', 'line', 'url'), ('path', 'sha256'))
    path = resolve(directory, source['path'])
    if path not in samples:
        raw = path.read_bytes()
        samples[path] = (sha(raw), raw)
    digest, raw = samples[path]
    if digest != source['sha256']:
        raise ValueError('Model source digest mismatch')
    inputs[str(path)] = digest
    if selection == 'native_verified':
        from miliastra.native.scene import static_objects

        key = (path, digest)
        if key not in samples:
            samples[key] = {record['template_id'] for record in static_objects(raw, version=version)}
        if ident not in samples[key]:
            raise ValueError('Model template is absent from native static sample: ' + str(ident))
    elif 'line' in source and (type(source['line']) is not int
                              or not 1 <= source['line'] <= len(raw.decode('utf-8-sig').splitlines())):
        raise ValueError('Model source line absent')
    dims = row.get('dimensions')
    if dims is not None:
        from miliastra.native.scene import vector

        dims = vector(dims, 'Model dimensions')
        if min(dims) < 0:
            raise ValueError('Model dimensions must be nonnegative')
    dimensions_evidence = 'not_checked'
    if 'dimensions_source' in row:
        from miliastra.native.scene import vector

        evidence = row['dimensions_source']
        schema(evidence, ('path', 'sha256'), ('path', 'sha256'))
        measurement_path = resolve(directory, evidence['path'])
        measurement_raw = measurement_path.read_bytes()
        measurement_hash = sha(measurement_raw)
        if measurement_hash != evidence['sha256']:
            raise ValueError('Model dimension source digest mismatch')
        measurement = json.loads(measurement_raw.decode('utf-8-sig'))
        if (not isinstance(measurement, dict) or type(measurement.get('template_id')) is not int
                or measurement['template_id'] != ident
                or vector(measurement.get('dimensions_m'), 'Measured model dimensions') != dims):
            raise ValueError('Model dimensions differ from their measurement record')
        inputs[str(measurement_path)] = measurement_hash
        dimensions_evidence = 'matching_measurement_record_only'
        method = measurement.get('method')
        if (selection == 'native_verified' and measurement.get('sample_sha256') == digest
                and measurement.get('version') == version and measurement.get('mode') == row['mode']
                and isinstance(method, str) and method.strip()):
            dimensions_evidence = 'sample_bound_measurement_record'
    deps = row.get('dependencies')
    if deps is not None and (not isinstance(deps, list) or any(
        not isinstance(d, dict) or set(d) != {'type', 'id'}
        or not isinstance(d['type'], str) or type(d['id']) is not int for d in deps
    )):
        raise ValueError('Invalid model dependencies')
    return {
        **row, 'id': ident, 'dimensions': dims, 'dependencies': deps, 'version': version,
        'source': {**source, 'path': str(path)}, 'dimensions_evidence': dimensions_evidence,
        'dimensions_verified': dimensions_evidence == 'sample_bound_measurement_record',
        'evidence': 'native_static_record' if selection == 'native_verified' else 'declared',
        'target_metadata': 'caller_declared' if selection == 'native_verified' else 'candidate',
    }


def listed_models(version, inputs, existing):
    """Static scenery from the bundled third-party object catalogue: IDs, names and sizes as listed.

    The rows are editor observations collected upstream, not native samples, so they
    carry selection 'catalogue_listed' and their dimensions stay unverified.
    """
    raw = LISTED_MODELS.read_bytes()
    record = read_json(LISTED_MODELS.with_name('SOURCE.json'))['files'][LISTED_MODELS.name]
    if sha(raw) != record['sha256']:
        raise ValueError('随包物件目录与 SOURCE.json 不一致')
    inputs[str(LISTED_MODELS)] = sha(raw)
    manifest = read_json(MODEL_BOUNDS.parents[1] / 'SOURCE.json')
    bound_file = manifest['files']['data/measured_bounds_seed.json']
    measured = MODEL_BOUNDS.read_bytes()
    if sha(measured) != bound_file['sha256']:
        raise ValueError('Bundled model bounds differ from SOURCE.json')
    inputs[str(MODEL_BOUNDS)] = bound_file['sha256']
    boxes = json.loads(measured)
    source = {**bound_file, 'source': manifest['source'], 'source_version': None,
              'scope': 'third_party_model_bounds_only'}
    rows = []
    for item in json.loads(raw.decode('utf-8'))['assets']:
        ident = item['id']
        if item['group'] not in LISTED_GROUPS or item.get('catalogOnly') or ident in existing:
            continue
        size = item.get('size')
        rows.append({
            'type': 'model', 'id': ident, 'name': item['name'], 'category': item['group'],
            'mode': None, 'dimensions': [float(v) for v in size] if size else None,
            'dependencies': None, 'selection': 'catalogue_listed', 'version': None,
            'candidate_for_version': version, 'evidence': 'third_party_catalogue',
            'dimensions_evidence': 'third_party_catalogue' if size else 'not_checked',
            'dimensions_verified': False,
            'source': {'path': str(LISTED_MODELS), 'sha256': record['sha256'], 'url': LISTED_SOURCE,
                       'blob_sha': record['git_blob_sha1'], 'source_version': None,
                       'version_basis': 'mixed_catalogue_without_per_model_version'},
            'collision': {'shape': None, 'template_default_solid': None, 'climbable': None},
        })
        box = boxes.get(str(ident))
        if box:
            # Same Blender Z-up to native Y-up conversion as the scene preview.
            low, high = ([box[key][i] for i in (0, 2, 1)] for key in ('lo', 'hi'))
            extent = [round(b - a, 6) for a, b in zip(low, high)]
            rows[-1]['bounds'] = {
                'min_m': low, 'max_m': high, 'size_m': extent, 'up_axis': 'Y', 'source': source,
                'delta_from_catalogue_m': [round(a - b, 6) for a, b in zip(extent, size)] if size else None,
            }
    return rows


def catalogue(version=DEFAULT_VERSION, extensions=(), *, include_model_candidates=False):
    samples = {}
    index, _, documents, digest = selection(version)
    document = documents[CHARACTER_TABLE]
    characters = index['character_ids'][document['source_version']]
    if characters['source_sha256'] != document['source_sha256'] or not characters['rows']:
        raise ValueError('Character IDs differ from the recorded document source')
    inputs = {str(CATALOGUE.resolve()): digest}
    provenance = {k: document[k] for k in ('path', 'sha256', 'source_kind', 'source_version',
                   'source_sha256', 'inherited', 'applicability', 'mirror_url', 'commit') if k in document}
    rows = [
        {'type':'character','id':ident,'name':name,'version':document['source_version'],'mode':'classic',
         'dimensions':None,'dependencies':None,'evidence':'documented',
         'source':{**provenance, 'source_line':line, 'url':document['official_url']}}
        for ident, name, line in characters['rows']
    ]
    for filename in extensions:
        path=Path(filename).resolve();raw=path.read_bytes();spec=json.loads(raw.decode('utf-8-sig'));inputs[str(path)]=sha(raw)
        schema(spec,('schema','version','resources'),('version','resources'))
        if spec['version']!=version:raise ValueError('Resource catalogue version mismatch')
        if not isinstance(spec['resources'],list):raise ValueError('Resource rows required')
        for row in spec['resources']:
            if isinstance(row, dict) and row.get('type') == 'model':
                rows.append(model_row(row, path.parent, version, inputs, samples))
                continue
            schema(row,('type','id','name','mode','dimensions','dependencies','source'),('type','id','name','mode','dimensions','dependencies','source'))
            if row['type']not in('character','image','template','sound','effect','item','equipment','skill','unit_status','faction','currency'):raise ValueError('Unsupported resource type')
            if type(row['id'])is not int or row['id']<0 or not isinstance(row['name'],str)or not row['name']:raise ValueError('Invalid resource identity')
            if row['mode']not in('classic','beyond','both'):raise ValueError('Invalid resource mode')
            dims=row['dimensions']
            if dims is not None and (not isinstance(dims,list)or len(dims)not in(2,3)or any(type(v)is not int or v<=0 for v in dims)):raise ValueError('Invalid resource dimensions')
            deps=row['dependencies']
            if deps is not None and (not isinstance(deps,list)or any(not isinstance(d,dict)or set(d)!={'type','id'}or not isinstance(d['type'],str)or type(d['id'])is not int for d in deps)):raise ValueError('Invalid resource dependencies')
            source=row['source'];schema(source,('path','sha256','line'),('path','sha256','line'))
            source_path=resolve(path.parent,source['path']);source_raw=source_path.read_bytes()
            if sha(source_raw)!=source['sha256']:raise ValueError('Resource provenance digest mismatch')
            if type(source['line'])is not int or not 1<=source['line']<=len(source_raw.decode('utf-8-sig').splitlines()):raise ValueError('Resource provenance line absent')
            inputs[str(source_path)]=sha(source_raw)
            rows.append({**row,'version':version,'evidence':'declared','source':{**source,'path':str(source_path)}})
    if include_model_candidates:
        raw = MODEL_CANDIDATES.read_bytes()
        inputs[str(MODEL_CANDIDATES)] = sha(raw)
        candidates = json.loads(raw)
        observations = candidates['template_id_observations'].get(version)
        for model in listed_models(version, inputs, {row['id'] for row in rows if row['type'] == 'model'}):
            # A template in a saved GIL says nothing about the catalogue's size or mode metadata.
            if observations and str(model['id']) in observations['record_ids']:
                model['template_id_evidence'] = {
                    **{k: v for k, v in observations.items() if k not in ('record_ids', 'observed_instance_solid')},
                    'source_version': version, 'record_id': observations['record_ids'][str(model['id'])],
                }
                model['collision']['instance_observation'] = {
                    **model['template_id_evidence'], 'scope': 'static_instance_collision_switch',
                    'solid': observations['observed_instance_solid'],
                }
            rows.append(model)
        existing = {row['id'] for row in rows if row['type'] == 'model' and row['id'] is not None}
        for model in candidates['models']:
            if model.get('id') not in existing:
                rows.append({
                    **model, 'type': 'model', 'id': model.get('id'), 'mode': None, 'version': None,
                    'dimensions': None, 'dependencies': None, 'candidate_for_version': version,
                    'evidence': 'declared', 'dimensions_evidence': 'not_checked', 'dimensions_verified': False,
                })
    seen=set()
    for row in rows:
        row['requested_version'] = version
        row['source_version'] = row['version']
        if row['evidence'] == 'documented':
            row['applicability'] = document['applicability']
        else:
            row['applicability'] = 'unversioned_candidate' if row['version'] is None else 'caller_declared'
        identity=(row['type'],row['id'] if row['id'] is not None else row['name'])
        if identity in seen:raise ValueError('Duplicate resource identity: '+str(identity))
        seen.add(identity)
    for row in rows:
        if row['dependencies']is not None:
            deps=[(d['type'],d['id'])for d in row['dependencies']]
            if len(deps)!=len(set(deps)):raise ValueError('Duplicate resource dependency')
            if set(deps)-seen:raise ValueError('Missing resource dependency')
    return {'schema':2,'version':version,'requested_version':version,
            'resources':sorted(rows,key=lambda r:(r['type'],r['id'] is None,r['id'] or 0,r['name'])),'inputs':inputs,
            'scope':('versioned_resource_metadata_and_model_candidates' if include_model_candidates else
                     'documented_characters_and_explicit_resource_metadata'),'complete_platform_catalogue':False,'host':'not_checked'}


def stage_catalogues(version, base, names, out):
    """Keep verified resource sources resolvable after moving or rebuilding a game."""
    from authoring_io import write_json

    paths = [resolve(base, p) for p in names]
    inputs = catalogue(version, paths)['inputs']
    folder = out / 'catalogues'
    folder.mkdir()
    relative = []
    for index, path in enumerate(paths):
        raw = path.read_bytes()
        if sha(raw) != inputs[str(path)]:
            raise ValueError('制作期间资源目录已更改')
        data = json.loads(raw.decode('utf-8-sig'))
        for row in data['resources']:
            for key in ('source', 'dimensions_source'):
                if key not in row:
                    continue
                reference = row[key]
                source = resolve(path.parent, reference['path'])
                digest = reference['sha256']
                if inputs.get(str(source)) != digest:
                    raise ValueError('未核对的资源来源')
                dest = folder / digest
                if not dest.exists():
                    body = source.read_bytes()
                    if sha(body) != digest:
                        raise ValueError('制作期间资源来源已更改')
                    dest.write_bytes(body)
                reference['path'] = dest.name
        local = folder / f'{index}.json'
        write_json(local, data)
        relative.append(local.relative_to(out).as_posix())
    return relative


def check(path):
    path=Path(path).resolve();spec=read_json(path)
    schema(spec,('schema','version','mode','catalogues','uses','check_client'),('version','mode','uses'))
    if 'check_client'in spec and type(spec['check_client'])is not bool:raise ValueError('check_client must be boolean')
    if spec['mode']not in('classic','beyond'):raise ValueError('Resource usage mode required')
    if not isinstance(spec.get('catalogues',[]),list)or not isinstance(spec['uses'],list)or not spec['uses']:raise ValueError('Resource usage list required')
    result=catalogue(spec['version'],[resolve(path.parent,p)for p in spec.get('catalogues',[])])
    rows={(r['type'],r['id']):r for r in result['resources']};checks=[];errors=[];unknown=[]
    for use in spec['uses']:
        schema(use,('type','id','dimensions','require_dependencies','accept_declared'),('type','id'))
        if not isinstance(use['type'],str)or type(use['id'])is not int:raise ValueError('Invalid resource usage identity')
        for option in('require_dependencies','accept_declared'):
            if option in use and type(use[option])is not bool:raise ValueError('Resource usage option must be boolean')
        queue=[(use['type'],use['id'])];visited=set();closure=[]
        while queue:
            identity=queue.pop(0)
            if identity in visited:continue
            visited.add(identity);row=rows.get(identity);record={'type':identity[0],'id':identity[1]}
            if row is None:errors.append({**record,'error':'resource absent'});continue
            closure.append(record)
            if row['mode']not in(spec['mode'],'both'):errors.append({**record,'error':'mode mismatch'})
            if row['evidence']=='declared'and (row['type']=='model' or not use.get('accept_declared',False)):unknown.append({**record,'error':'resource metadata only declared'})
            if identity==(use['type'],use['id'])and 'dimensions'in use:
                if row['dimensions']is None:unknown.append({**record,'error':'resource dimensions unknown'})
                elif row['type']=='model' and not row['dimensions_verified']:
                    unknown.append({**record,'error':'model dimensions lack a sample-bound measurement record'})
                elif row['dimensions']!=use['dimensions']:errors.append({**record,'error':'resource dimensions mismatch'})
            if use.get('require_dependencies',False)and row['dependencies']is None:unknown.append({**record,'error':'dependency completeness unknown'})
            queue.extend((d['type'],d['id'])for d in row['dependencies']or[])
        checks.append({'request':use,'closure':closure})
    result.update(status='failed'if errors else'not_checked'if unknown else'passed',checks=checks,errors=errors,unresolved=unknown,
                  artifact_references_verified=False,check_client=spec.get('check_client',False))
    result['inputs'][str(path)]=sha(path.read_bytes())
    for filename,digest in result['inputs'].items():
        if sha(Path(filename).read_bytes())!=digest:raise ValueError('Resource input changed')
    if errors or unknown:
        from preflight_advice import resource_advice
        result['advice'] = list(resource_advice(result, spec['mode']))
    return result


def check_client(report,resources):
    """Use already source-bound API facts; never scan strings or execute Lua."""
    sources={'StaticReference':'image','Item':'item','Equipment':'equipment','Skill':'skill',
             'UnitStatus':'unit_status','Faction':'faction','Currency':'currency','Prefab':'template'}
    allowed={(c['request']['type'],c['request']['id'])for c in resources['checks']}
    errors=[];unknown=[];references=[]
    for script in report['scripts']:
        api=script.get('api')
        if api is None:
            unknown.append({'mapping':script['mapping'],'error':'source-bound API analysis absent'});continue
        if api['status']!='passed':
            unknown.append({'mapping':script['mapping'],'error':'API analysis incomplete'})
        for call in api['calls']:
            if (call['owner'],call['name'])!=('ClientUIImageControl','SetImage'):continue
            location={'mapping':script['mapping'],'body_sha256':script['body_sha256'],'line':call['line'],'range':call['range'],'operation':'SetImage'}
            args=call['arguments'];source=args[0]if args else None;ident=args[1]if len(args)>1 else None
            kind=sources.get(source.get('value'))if source and source.get('enum')=='Enum.ImageSource'else None
            value=ident.get('value')if ident else None
            if kind is None or type(value)is not int:
                item={**location,'resolution':'dynamic','error':'image source or resource ID unresolved'};unknown.append(item)
            elif (kind,value)not in allowed:
                item={**location,'type':kind,'id':value,'resolution':'undeclared','error':'resource missing from explicit uses'};errors.append(item)
            else:item={**location,'type':kind,'id':value,'resolution':'declared_and_checked'}
            references.append(item)
    if resources['status']!='passed':errors.append({'error':'resource contract has not passed'})
    return {'schema':2,'status':'failed'if errors else'not_checked'if unknown else'passed',
            'scope':'resolved_client_SetImage_calls','input_sha256':report['input_sha256'],
            'references':references,'errors':errors,'unresolved':unknown,'complete_reference_index':False,
            'native_resource_references':'not_checked','editor':'not_checked','host':'not_checked'}


def preview_candidates(resource_type, inputs):
    """Search only. Never satisfy a dependency, a write contract or a Lua API check."""
    raw = PREVIEW_73.read_bytes()
    digest = sha(raw)
    if digest != PREVIEW_73_SHA256:
        raise ValueError('Bundled preview metadata changed')
    inputs[str(PREVIEW_73)] = digest
    data = json.loads(raw)
    version = data['version']

    def candidate(kind, ident, name, category):
        source = dict(data['sources'][kind], path='scripts/' + PREVIEW_73.name,
                      sha256=digest, source_version=version)
        return dict(type=kind, id=ident, name=name, category=category, mode=None, source=source,
                    version=version, requested_version=version, source_version=version,
                    dimensions=None, dependencies=None, evidence='third_party_preview',
                    applicability='preview_only', native_write_evidence='none', host='not_checked')

    if resource_type in (None, 'model'):
        for ident, name, category, terms in data['models']:
            yield dict(candidate('model', ident, name, category), keywords=terms, selection='preview_only',
                       dimensions_verified=False, dimensions_evidence='not_checked',
                       collision=dict(shape=None, template_default_solid=None, climbable=None))
    if resource_type in (None, 'image'):
        for first, last in data['image_ranges']:
            for ident in range(first, last + 1):
                row = candidate('image', ident, f'静态图片 {ident}', 'StaticReference')
                hint = data['image_hints'].get(str(ident))
                if hint:
                    row.update(keywords=hint, keywords_source=data['sources']['image_hints'])
                yield row


def search(version=DEFAULT_VERSION, query='', resource_type=None, mode=None, catalogues=(), limit=None):
    if mode not in (None, 'classic', 'beyond'):
        raise ValueError('Resource search mode must be classic or beyond')
    if not isinstance(query, str) or type(limit) not in (int, type(None)) or limit is not None and limit < 1:
        raise ValueError('Resource search requires a string and a positive limit')
    result = catalogue(version, catalogues, include_model_candidates=resource_type in (None, 'model'))
    if resource_type == 'person_action' and version == '7.3':
        from person_actions import resources
        result['resources'].extend(resources(result['inputs']))
        result['scope'] = 'person_model_presets'
    media = ('sound', 'effect', 'image')
    existing = {(row['type'], row['id']): row for row in result['resources']}
    for kind, lookup in (('icon', component_icons), ('ui_effect', ui_effects)):
        if resource_type in (None, kind):
            result['resources'].extend(lookup(version, result['inputs']))
    if resource_type == 'icon':
        result['scope'] = 'observed_component_icon_fields'
    elif resource_type == 'ui_effect':
        result['scope'] = 'ui_and_screen_effect_metadata'
    for kind in media:
        if resource_type not in (None, kind):
            continue
        observations = media_observations(version, kind, result['inputs'])
        for row in observations:
            if (row['type'], row['id']) not in existing:
                existing[row['type'], row['id']] = row
                result['resources'].append(row)
        for row in two_d_index(version, kind, result['inputs']):
            known = existing.get((row['type'], row['id']))
            if known is None:
                existing[row['type'], row['id']] = row
                result['resources'].append(row)
            elif 'description' in row and 'description' not in known:
                # Preserve the selected evidence and attach the listening note as a search aid.
                known.update(description=row['description'], description_basis=row['description_basis'],
                             description_source=row['source'])
                if ('identity_evidence' in row and known['name'] == row['name']
                        and known['evidence'] == 'third_party_editor_observation'):
                    known['identity_evidence'] = row['identity_evidence']
        result['scope'] = 'resource_metadata_and_editor_observations'
    if version == '7.3' and resource_type in (None, 'image', 'effect', 'ui_effect'):
        from media_review import enrich
        enrich(result['resources'], resource_type, result['inputs'])
    normalized = normalize('NFKC', query).casefold().strip()
    terms = normalized.split()
    exact_id = re.fullmatch(r'[0-9]+', normalized) is not None
    if version == '7.3' and resource_type in (None, 'model', 'image'):
        # Look up the final catalogue after all ID reviews and project overrides.
        selected = {(r['type'], r['id']): r for r in result['resources']}
        for row in preview_candidates(resource_type, result['inputs']):
            match = selected.get((row['type'], row['id']))
            if match is None:
                result['resources'].append(row)
            elif (match['evidence'] == 'third_party_id' and 'keywords' in row
                  and 'keywords' not in match and 'keywords_source' in row):
                match.update(keywords=row['keywords'], keywords_source=row['keywords_source'])
    matches = [
        row for row in result['resources']
        if (resource_type is None or row['type'] == resource_type)
        and (mode is None or row['mode'] in (None, mode, 'both'))
        and (str(row['id']) == normalized if exact_id else all(
            term in normalize('NFKC', ' '.join(
                str(row.get(key) or '') for key in ('name', 'subject', 'id', 'type', 'category', 'description', 'keywords')
            )).casefold()
            for term in terms
        ))
    ]
    if resource_type is None:
        matches.sort(key=lambda row: (normalize('NFKC', row['name']).casefold() != normalized,
                                      row['version'] != version, row['type'], row['id'] or 0))
    elif resource_type in (*media, 'icon', 'ui_effect'):
        matches.sort(key=lambda row: (row['version'] != version, row['id']))
    # Keep verified and project rows ahead of search-only hits on the first page.
    matches.sort(key=lambda row: row['evidence'] == 'third_party_preview')
    # Count every match, before pagination. A query target never upgrades an observation.
    coverage = {}
    for row in matches:
        key = row['source_version'] or 'unknown'
        coverage[key] = coverage.get(key, 0) + 1
    from collections import Counter
    result['matches_by_type'] = dict(Counter(row['type'] for row in matches))
    result['matches_by_source_version'] = coverage
    if resource_type in ('sound', 'image', 'effect', 'ui_effect') and version == '7.3':
        result['matched_identities_73'] = sum('identity_evidence' in row for row in matches)
    if resource_type in ('model', 'effect') and version == '7.3':
        _, _, documents, _ = selection(version)
        ids = ('mhrutdio6904', 'mhmshmimtegs') if resource_type == 'model' else ('mh4ppo02m1o8',)
        result['attachment_rules'] = {
            'scope': 'entity' if resource_type == 'model' else 'effect_playback_component',
            'sources': [{**{key: documents[ident][key] for key in ('id', 'official_url', 'source_version',
                          'source_sha256', 'mirror_url')}, 'source_lines': list(MODEL_GUIDES[ident])} for ident in ids],
        }
        if resource_type == 'model':
            result['attachment_rules'].update(default_point='中心原点', local_offset_m=[0, 0, 0],
                                                custom_point_follows_bone=False, model_specific_points=None)
        else:
            result['attachment_rules'].update(point_types=['固有挂接点', '额外挂接点'],
                                                offset_and_rotation_relative_to='attachment_point')
    result['resources'] = matches[:limit]
    result['matches'] = len(matches)
    return result


def main(argv=None):
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='operation',required=True)
    query=sub.add_parser('search');query.add_argument('query',nargs='?',default='');query.add_argument('--version');query.add_argument('--catalogue',action='append',default=[])
    query.add_argument('--type',dest='resource_type');query.add_argument('--mode',choices=['classic','beyond']);query.add_argument('--limit',type=int,default=20)
    from project_target import add_project, arguments
    add_project(query)
    verify=sub.add_parser('check');verify.add_argument('spec');verify.add_argument('--out')
    args=parser.parse_args(argv)
    if args.operation=='search':
        result=search(**arguments(args), query=args.query, resource_type=args.resource_type, limit=args.limit)
    else:
        result=check(args.spec)
        if args.out:
            with Path(args.out).open('x',encoding='utf-8')as output:json.dump(result,output,ensure_ascii=False,indent=2)
    print(json.dumps(result,ensure_ascii=False));return 0 if result.get('status','passed')=='passed'else 1
