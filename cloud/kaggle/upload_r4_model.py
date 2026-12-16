"""Upload only the checked public model directory as a unique private Dataset."""
import json,os,re,subprocess
from pathlib import Path
from kaggle.api.kaggle_api_extended import KaggleApi
from kagglesdk.datasets.types.dataset_api_service import ApiGetDatasetRequest

def main():
    if os.environ.get('GITHUB_RUN_ATTEMPT')!='1': raise RuntimeError('NO_RETRY')
    run=os.environ['GITHUB_RUN_ID']
    if not re.fullmatch(r'[0-9]{6,20}',run): raise RuntimeError('RUN_ID')
    root=Path(os.environ['RUNNER_TEMP'])/'r4-public-model'
    slug='audiobook-ch1-model-r4-'+run
    ref='dannymorozov/'+slug
    meta=json.loads((root/'dataset-metadata.json').read_text())
    manifest=json.loads((root/'model-manifest.json').read_text())
    if meta['id']!=ref or manifest['model']!='Qwen/Qwen3-TTS-12Hz-1.7B-Base' or manifest['revision']!='fd4b254389122332181a7c3db7f27e918eec64e3': raise RuntimeError('IDENTITY')
    if set(p.name for p in root.iterdir())!={'model','model-manifest.json','dataset-metadata.json'}: raise RuntimeError('UNEXPECTED_UPLOAD_CONTENT')
    if any(p.is_symlink() for p in root.rglob('*')): raise RuntimeError('SYMLINK')
    api=KaggleApi();api.authenticate()
    if api.get_config_value('username')!='dannymorozov': raise RuntimeError('ACCOUNT_MISMATCH')
    print('PRIVATE_PUBLIC_MODEL_UPLOAD_INTENT',ref,flush=True)
    # Unique run-specific name. No --public, no version replacement, no retry.
    subprocess.run(['kaggle','datasets','create','-p',str(root),'-r','zip','-q'],check=True,timeout=900)
    print('MODEL_DATASET_CREATE_RETURNED',ref,flush=True)
    req=ApiGetDatasetRequest();req.owner_slug='dannymorozov';req.dataset_slug=slug
    with api.build_kaggle_client() as client:
        obj=client.datasets.dataset_api_client.get_dataset(req).to_dict()
    if obj.get('ref')!=ref or obj.get('isPrivate') is not True or obj.get('currentVersionNumber')!=1: raise RuntimeError('DATASET_READBACK_PENDING_OR_FAILED')
    print('MODEL_DATASET_PRIVATE_METADATA_PASS',ref+'/1',flush=True)
    # Dataset ingestion may still be pending; verify file list in a separate read-only check.
    fl=api.dataset_list_files(ref+'/1')
    if fl.error_message or fl.next_page_token or not fl.files: raise RuntimeError('DATASET_FILES_PENDING')
    print('MODEL_DATASET_FILE_NAMES',json.dumps(sorted(f.name for f in fl.files)),flush=True)

if __name__=='__main__': main()
