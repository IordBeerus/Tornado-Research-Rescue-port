import sys; sys.path.insert(0, '/home/claude/rip')
import compute_rebuild as c
cs = c.load_asset(sys.argv[1])
v = [x for x in cs['variants'] if x['targetRenderer'] == 2][0]
for k in v['kernels']:
    print(k['name'], [u['keywords'] for u in k['uniqueVariants']], k.get('variantIndices'), k.get('localKeywords'), k.get('globalKeywords'), k.get('dynamicKeywords'))
