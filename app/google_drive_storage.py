"""CPK5 archive storage on a personal Drive, using the least-privilege drive.file scope.

No Google API call is performed on import. No deletes, updates, sharing,
or access to an unrelated folder. Uploads require explicit CLI approval.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from app.drive_archive import (
    CATEGORIES, FORMAT, MAX_ARCHIVE, CHUNK, ArchiveIntegrityError,
    digest_file, inspect_archive, restore_archive, archived_d1_snapshot,
)
from app.pmu_archive_reader import canonical_json, sha_json, SnapshotRef

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/drive.file"
FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,mimeType,parents,trashed,appProperties,size,sha256Checksum,md5Checksum,ownedByMe,shared"
DEFAULT_RESERVE = 2_000_000_000
UPLOAD_CHUNK = 4 * 1024 * 1024  # 16 * 256 KiB; required by resumable upload protocol


class DriveError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # In particular, don't send an OAuth bearer to another host.
        return None


class Transport:
    def request(self, method, url, *, headers=None, body=None, limit=2_000_000, sink=None):
        request = Request(url,data=body,headers=headers or {},method=method)
        try:
            try:
                response = build_opener(_NoRedirect).open(request,timeout=60)
            except HTTPError as exc:
                # 308 Resume Incomplete is part of the upload protocol; no redirect.
                response = exc
            with response:
                status = response.code
                rh = {k.lower():v for k,v in response.headers.items()}
                if sink is None or status != 200:
                    data = response.read(limit+1)
                    if len(data)>limit:
                        raise DriveError("Réponse Google trop volumineuse.")
                    return status,rh,data
                count=0
                while block := response.read(CHUNK):
                    count += len(block)
                    if count>limit:
                        raise DriveError("Téléchargement Google trop volumineux.")
                    sink.write(block)
                return status,rh,b""
        except (URLError,TimeoutError,OSError) as exc:
            # Don't include URL (a resumable session URL is sensitive), headers,
            # response body or credentials in application exceptions/logs.
            raise DriveError("Communication Google Drive interrompue.") from None


class OAuthRefresh:
    def __init__(self,client_id,client_secret,refresh_token,*,transport=None,clock=time.monotonic):
        if not all(isinstance(x,str) and x.strip() for x in (client_id,client_secret,refresh_token)):
            raise DriveError("Autorisation OAuth Google Drive non configurée.")
        self._secret = (client_id,client_secret,refresh_token)
        self._transport = transport or Transport()
        self._clock = clock
        self._token = None
        self._expires = 0

    def token(self):
        if self._token and self._clock()<self._expires:
            return self._token
        client_id,client_secret,refresh_token=self._secret
        data=urlencode(dict(client_id=client_id,client_secret=client_secret,refresh_token=refresh_token,
                            grant_type="refresh_token")).encode()
        status,_,raw=self._transport.request("POST",TOKEN_URL,headers={"Content-Type":"application/x-www-form-urlencoded"},body=data)
        if status!=200:
            raise DriveError(f"Renouvellement OAuth refusé (HTTP {status}); vérifiez l'autorisation.")
        try:
            result=json.loads(raw)
            token=result["access_token"]
            expires=int(result["expires_in"])
            if not isinstance(token,str) or not token or expires<=0:
                raise ValueError()
            if "scope" in result and set(result["scope"].split()) != {SCOPE}:
                raise DriveError("Autorisation OAuth différente du périmètre drive.file demandé.")
            if result.get("token_type","Bearer").lower()!="bearer":
                raise ValueError()
        except (KeyError,TypeError,ValueError,AttributeError) as exc:
            raise DriveError("Réponse OAuth Google invalide.") from None
        self._token=token
        self._expires=self._clock()+max(0,expires-60)
        return token


def _q(value):
    if not isinstance(value,str) or not value:
        raise DriveError("Identifiant/requête Google invalide.")
    return "'" + value.replace("\\","\\\\").replace("'","\\'") + "'"


def _id(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}",value):
        raise DriveError("Identifiant Google Drive invalide.")
    return value


def _session_url(url):
    parsed=urlsplit(url or "")
    if (parsed.scheme!="https" or parsed.netloc!="www.googleapis.com" or
        parsed.path!="/upload/drive/v3/files" or parsed.fragment or not parsed.query):
        raise DriveError("URL de session Google inattendue.")
    return url


class DriveClient:
    def __init__(self,oauth,expected_email,*,transport=None,reserve=DEFAULT_RESERVE):
        if not isinstance(expected_email,str) or "@" not in expected_email or not expected_email.strip():
            raise DriveError("Adresse du propriétaire Drive à confirmer.")
        if type(reserve) is not int or reserve<0:
            raise DriveError("Réserve de capacité invalide.")
        self.oauth=oauth
        self.expected_email=expected_email.strip().casefold()
        self.transport=transport or Transport()
        self.reserve=reserve

    @classmethod
    def from_env(cls):
        transport=Transport()
        try:
            reserve=int(os.environ.get("CPK5_DRIVE_RESERVE_BYTES",str(DEFAULT_RESERVE)))
        except ValueError:
            raise DriveError("Réserve de capacité invalide.") from None
        oauth=OAuthRefresh(os.environ.get("CPK5_DRIVE_CLIENT_ID"),os.environ.get("CPK5_DRIVE_CLIENT_SECRET"),
                           os.environ.get("CPK5_DRIVE_REFRESH_TOKEN"),transport=transport)
        return cls(oauth,os.environ.get("CPK5_DRIVE_OWNER_EMAIL"),transport=transport,reserve=reserve)

    def _request(self,method,url,*,headers=None,body=None,limit=2_000_000,sink=None):
        return self.transport.request(method,url,headers={"Authorization":f"Bearer {self.oauth.token()}",
                       **(headers or {})},body=body,limit=limit,sink=sink)

    def _json(self,method,url,params=None,body=None,expected=(200,)):
        if params:
            url+="?"+urlencode(params)
        headers={"Accept":"application/json"}
        raw=None
        if body is not None:
            raw=canonical_json(body).encode()
            headers["Content-Type"]="application/json; charset=UTF-8"
        status,_,data=self._request(method,url,headers=headers,body=raw)
        if status not in expected:
            raise DriveError(f"Google Drive HTTP {status}. Aucun écrasement automatique.")
        try:
            result=json.loads(data)
        except (json.JSONDecodeError,UnicodeDecodeError):
            raise DriveError("Réponse Google Drive non JSON.") from None
        if not isinstance(result,dict):
            raise DriveError("Réponse Google Drive invalide.")
        return result

    def status(self):
        result=self._json("GET",API+"/about",{"fields":"user(emailAddress),storageQuota(limit,usage,usageInDrive,usageInDriveTrash)"})
        actual=result.get("user",{}).get("emailAddress")
        if not isinstance(actual,str) or actual.casefold()!=self.expected_email:
            raise DriveError("Compte Google Drive différent du propriétaire confirmé.")
        q=result.get("storageQuota",{})
        try:
            total=int(q["limit"]); usage=int(q["usage"])
            if total<0 or usage<0:
                raise ValueError()
        except (KeyError,ValueError,TypeError):
            # No write if quota cannot be ascertained for this personal account.
            raise DriveError("Quota Google non disponible; aucune écriture autorisée.") from None
        return {"account_verified":True,"limit_bytes":total,"used_bytes":usage,
                "available_bytes":max(0,total-usage),"reserve_bytes":self.reserve,
                "archive_budget_bytes":max(0,total-usage-self.reserve)}

    def _list(self,query):
        items=[]; page=None; seen=set()
        for _ in range(1000):
            params={"q":query+" and trashed = false","fields":"nextPageToken,incompleteSearch,files("+FIELDS+")","pageSize":100}
            if page:
                params["pageToken"]=page
            result=self._json("GET",API+"/files",params)
            files=result.get("files")
            if result.get("incompleteSearch") or not isinstance(files,list):
                raise DriveError("Recherche Drive incomplète.")
            items.extend(files)
            page=result.get("nextPageToken")
            if not page:
                return items
            if page in seen:
                raise DriveError("Pagination Drive incohérente.")
            seen.add(page)
        raise DriveError("Trop de pages Drive; affiner la recherche.")

    def _file(self,file_id):
        return self._json("GET",API+"/files/"+_id(file_id),{"fields":FIELDS})

    def _folder_matches(self,item,marker,*,parent=None):
        return (item.get("mimeType")==FOLDER and item.get("trashed") is False and item.get("ownedByMe") is True and item.get("shared") is False
                and all(item.get("appProperties",{}).get(k)==v for k,v in marker.items())
                and (parent is None or item.get("parents")==[parent]))

    def _find_or_create_folder(self,name,marker,*,parent=None):
        key,value=next(iter(marker.items()))
        query=f"mimeType = '{FOLDER}' and appProperties has {{ key={_q(key)} and value={_q(value)} }}"
        if parent:
            query+=f" and {_q(parent)} in parents"
        found=self._list(query)
        if len(found)>1 or found and not self._folder_matches(found[0],marker,parent=parent):
            raise DriveError("Dossier CPK5 ambigu ou non détenu par le propriétaire.")
        if found:
            return _id(found[0]["id"])
        body={"name":name,"mimeType":FOLDER,"appProperties":marker}
        if parent:
            body["parents"]=[parent]
        result=self._json("POST",API+"/files",{"fields":FIELDS},body,expected=(200,201))
        if not self._folder_matches(result,marker,parent=parent):
            raise DriveError("Dossier créé non vérifiable; intervention requise.")
        return _id(result["id"])

    def init(self):
        status=self.status()
        if status["archive_budget_bytes"]<=0:
            raise DriveError("Réserve de capacité atteinte.")
        root=self._find_or_create_folder("CPK5 Intelligence",{"cpk5_root":FORMAT})
        folders={key:self._find_or_create_folder(name,{"cpk5_category":key},parent=root)
                 for key,name in CATEGORIES.items()}
        return {"root_id":root,"folders":folders,"status":status}

    def _category_folder(self,root,category):
        root=_id(root)
        if category not in CATEGORIES or not self._folder_matches(self._file(root),{"cpk5_root":FORMAT}):
            raise DriveError("Racine CPK5 détenue et initialisée requise.")
        query=f"{_q(root)} in parents and mimeType = '{FOLDER}' and appProperties has {{ key='cpk5_category' and value={_q(category)} }}"
        found=self._list(query)
        if len(found)!=1 or not self._folder_matches(found[0],{"cpk5_category":category},parent=root):
            raise DriveError("Dossier de catégorie CPK5 absent ou ambigu; initialiser à nouveau.")
        return _id(found[0]["id"])

    @staticmethod
    def _archive_matches(item,parent,category,digest,size=None):
        props=item.get("appProperties",{})
        if (item.get("parents")!=[parent] or item.get("trashed") is not False or item.get("ownedByMe") is not True or item.get("shared") is not False
                or item.get("mimeType")!="application/zip" or props.get("cpk5_format")!=FORMAT
                or props.get("cpk5_category")!=category or props.get("cpk5_sha256")!=digest):
            raise DriveError("Fichier Drive hors périmètre CPK5 ou métadonnées invalides.")
        try:
            remote_size=int(item["size"])
            if not 0<remote_size<=MAX_ARCHIVE or size is not None and remote_size!=size:
                raise ValueError()
        except (KeyError,TypeError,ValueError):
            raise DriveError("Taille Drive divergente.") from None
        checksum=item.get("sha256Checksum")
        if checksum is not None and checksum!=digest:
            raise DriveError("SHA-256 calculé par Drive divergent.")
        return remote_size

    def _download_verified(self,item,path,parent,category,digest,size=None):
        remote_size=self._archive_matches(item,parent,category,digest,size)
        with Path(path).open("xb") as out:
            url=API+"/files/"+_id(item["id"])+"?alt=media"
            status,_,_=self._request("GET",url,sink=out,limit=remote_size)
        if status!=200 or digest_file(path)!=(digest,remote_size):
            raise DriveError("Téléchargement de vérification divergent.")
        inspect_archive(path,expected_sha=digest)

    def _send_archive(self,path,metadata,size):
        params=urlencode({"uploadType":"resumable","fields":FIELDS})
        status,headers,_=self._request("POST",UPLOAD+"/files?"+params,
            headers={"Content-Type":"application/json; charset=UTF-8","X-Upload-Content-Type":"application/zip",
                     "X-Upload-Content-Length":str(size)},body=canonical_json(metadata).encode())
        if status!=200:
            raise DriveError(f"Initialisation du transfert refusée (HTTP {status}).")
        session=_session_url(headers.get("location"))
        position=0
        # A failed/ambiguous request stops: don't blindly retry a create.
        # Next explicit sync first looks for the content fingerprint.
        with Path(path).open("rb") as f:
            while position<size:
                block=f.read(min(UPLOAD_CHUNK,size-position))
                if not block:
                    raise DriveError("Fichier local modifié pendant le transfert.")
                end=position+len(block)-1
                status,h,data=self._request("PUT",session,headers={"Content-Type":"application/zip",
                    "Content-Length":str(len(block)),"Content-Range":f"bytes {position}-{end}/{size}"},body=block)
                if status in (200,201) and end+1==size:
                    try:
                        item=json.loads(data)
                    except (json.JSONDecodeError,UnicodeDecodeError):
                        raise DriveError("Fin de transfert ambiguë; relister avant de relancer.") from None
                    if not isinstance(item,dict) or "id" not in item:
                        raise DriveError("Identifiant de transfert manquant.")
                    return item
                if status!=308:
                    raise DriveError(f"Transfert interrompu (HTTP {status}); relister avant relance.")
                received=h.get("range")
                if received!=f"bytes=0-{end}":
                    raise DriveError("Octets transférés non confirmés; arrêter sans relance aveugle.")
                position=end+1
        raise DriveError("Transfert incomplet; aucune archive vérifiée.")

    def upload(self,root,path,*,d1_ref=None):
        # Validate the account, actual archive and its category. No write of raw
        # arbitrary files; a semantic restore in a private directory is checked.
        status=self.status()
        path=Path(path)
        archive=inspect_archive(path)
        digest,size=archive["sha256"],archive["size"]
        category=archive["manifest"]["category"]
        if path.name!=f"cpk5-{category}-{digest}.zip":
            raise DriveError("Nom content-addressed du ZIP invalide.")
        parent=self._category_folder(root,category)
        query=f"{_q(parent)} in parents and appProperties has {{ key='cpk5_sha256' and value={_q(digest)} }}"
        existing=self._list(query)
        if len(existing)>1:
            raise DriveError("Plusieurs archives portant le même hash; revue manuelle requise.")
        with tempfile.TemporaryDirectory(prefix="cpk5-verify-") as tmp:
            tmp=Path(tmp)
            # Copy once to a private staged path using verified exact bytes so
            # later changes to the source cannot affect uploaded content.
            staged=tmp/path.name
            with path.open("rb") as src, staged.open("xb") as dst:
                remaining=size
                while block:=src.read(CHUNK):
                    remaining-=len(block)
                    if remaining<0:
                        raise DriveError("Archive locale modifiée.")
                    dst.write(block)
            if digest_file(staged)!=(digest,size):
                raise DriveError("Archive locale modifiée.")
            restore_archive(staged,tmp/"verify-entry",expected_sha=digest)
            marker={}
            if d1_ref is not None:
                if (not isinstance(d1_ref,SnapshotRef) or category!="raw"
                        or archive["manifest"]["metadata"].get("snapshot_count")!=1
                        or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",d1_ref.snapshot_id)
                        or archived_d1_snapshot(tmp/"verify-entry",d1_ref.snapshot_id).ref!=d1_ref):
                    raise DriveError("Marqueur D1 non justifié par une archive individuelle vérifiée.")
                marker={"cpk5_d1_id":d1_ref.snapshot_id,"cpk5_d1_day":d1_ref.race_date,
                        "cpk5_d1_ref":sha_json(vars(d1_ref))}
            if existing:
                item=self._file(existing[0]["id"])
                existing_props=item.get("appProperties",{})
                if marker and "cpk5_d1_id" in existing_props and any(existing_props.get(k)!=v for k,v in marker.items()):
                    raise DriveError("Marqueur D1 existant incompatible.")
                action="ALREADY_PRESENT"
            else:
                if size>status["archive_budget_bytes"]:
                    raise DriveError("Quota insuffisant: réserve Gmail/Photos protégée.")
                metadata={"name":path.name,"mimeType":"application/zip","parents":[parent],
                          "appProperties":{"cpk5_sha256":digest,"cpk5_format":FORMAT,"cpk5_category":category,**marker}}
                created=self._send_archive(staged,metadata,size)
                item=self._file(created["id"])
                if marker and any(item.get("appProperties",{}).get(k)!=v for k,v in marker.items()):
                    raise DriveError("Marqueur D1 distant non confirmé.")
                action="UPLOADED"
            # Full byte read-back; metadata/hash alone are not enough.
            self._download_verified(item,tmp/"readback.zip",parent,category,digest,size)
        return {"status":action+"_VERIFIED","file_id":item["id"],"sha256":digest,"size":size,"category":category}

    def d1_day_index(self,root,race_date):
        """Remote recovery index, scoped to one owner/day/private RAW folder.
        A server-calculated SHA is a metadata check, not a new full read-back.
        If unavailable, the caller must restore and verify the ZIP.
        """
        from datetime import date
        if date.fromisoformat(race_date).isoformat()!=race_date:
            raise DriveError("Date D1 invalide.")
        self.status()
        parent=self._category_folder(root,"raw")
        items=self._list(f"{_q(parent)} in parents and appProperties has {{ key='cpk5_d1_day' and value={_q(race_date)} }}")
        result={}
        for item in items:
            props=item.get("appProperties",{})
            sid=props.get("cpk5_d1_id","")
            refhash=props.get("cpk5_d1_ref","")
            digest=props.get("cpk5_sha256","")
            if (props.get("cpk5_d1_day")!=race_date or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",sid)
                    or not re.fullmatch(r"[a-f0-9]{64}",refhash) or not re.fullmatch(r"[a-f0-9]{64}",digest)
                    or sid in result or item.get("name")!=f"cpk5-raw-{digest}.zip"):
                raise DriveError("Index distant D1 ambigu ou invalide.")
            size=self._archive_matches(item,parent,"raw",digest)
            result[sid]={"ref_sha256":refhash,"sha256":digest,"size":size,"file_id":_id(item["id"]),
                         "checksum_confirmed":item.get("sha256Checksum")==digest}
        return result

    def list_archives(self,root,category):
        self.status()
        parent=self._category_folder(root,category)
        result=[]
        for item in self._list(f"{_q(parent)} in parents and appProperties has {{ key='cpk5_format' and value={_q(FORMAT)} }}"):
            digest=item.get("appProperties",{}).get("cpk5_sha256")
            if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
                raise DriveError("Empreinte archive manquante.")
            size=self._archive_matches(item,parent,category,digest)
            result.append({"file_id":item["id"],"name":item["name"],"sha256":digest,"size":size})
        return result

    def restore(self,root,category,file_id,expected_sha,destination):
        self.status()
        if not re.fullmatch(r"[a-f0-9]{64}",expected_sha):
            raise DriveError("SHA-256 attendu obligatoire (depuis reçu indépendant).")
        if Path(destination).exists():
            raise FileExistsError("La destination existe; aucun écrasement.")
        parent=self._category_folder(root,category)
        item=self._file(file_id)
        with tempfile.TemporaryDirectory(prefix="cpk5-restore-") as tmp:
            path=Path(tmp)/"restore.zip"
            self._download_verified(item,path,parent,category,expected_sha)
            return restore_archive(path,destination,expected_sha=expected_sha)
