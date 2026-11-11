import { useParams, Link } from 'react-router-dom';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import {
  ArrowLeft, MessageSquare, RefreshCw, FileCode, Folder, CheckCircle2,
} from 'lucide-react';
import { useRepository, useRepositoryFiles } from '@/hooks/useRepositories';
import { repositoryService } from '@/services/repositories';
import { useState } from 'react';

export default function RepositoryDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [reindexing, setReindexing] = useState(false);

  const { data: repo, isLoading: repoLoading, refetch: refetchRepo } = useRepository(id || '');
  const { data: filesData, isLoading: filesLoading } = useRepositoryFiles(id || '');

  const files = filesData?.results || filesData?.data || [];

  const handleReindex = async () => {
    if (!id) return;
    try {
      setReindexing(true);
      await repositoryService.reindex(id);
      await refetchRepo();
    } catch {
      // handled
    } finally {
      setReindexing(false);
    }
  };

  if (repoLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-48" />
        <div className="grid gap-4 md:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      </div>
    );
  }

  const totalFiles = repo?.total_files ?? files.length;
  const totalChunks = repo?.total_chunks ?? 0;
  const totalSize = repo?.total_size_bytes ? `${Math.round(repo.total_size_bytes / 1024)} KB` : '0 KB';
  const languages = repo?.languages || {};

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center gap-4">
        <Link to="/app/repositories">
          <Button variant="ghost" size="icon"><ArrowLeft className="h-4 w-4" /></Button>
        </Link>
        <div className="flex-1">
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold">{repo?.name || 'Repository'}</h1>
            <Badge variant={repo?.status === 'ready' ? 'default' : 'secondary'}>
              {repo?.status || 'pending'}
            </Badge>
          </div>
          <p className="text-sm text-muted-foreground">{repo?.description || 'No description provided'}</p>
        </div>
        <div className="flex gap-2">
          <Link to={`/app/chat?repo=${id}`}>
            <Button variant="outline"><MessageSquare className="h-4 w-4" /> Chat</Button>
          </Link>
          <Button variant="outline" onClick={handleReindex} disabled={reindexing}>
            <RefreshCw className={`h-4 w-4 ${reindexing ? 'animate-spin' : ''}`} />
            {reindexing ? 'Reindexing...' : 'Reindex'}
          </Button>
        </div>
      </div>

      {/* Stats */}
      <div className="grid gap-4 md:grid-cols-3">
        {[
          { label: 'Files', value: totalFiles.toString(), icon: FileCode },
          { label: 'Chunks', value: totalChunks.toString(), icon: Folder },
          { label: 'Size', value: totalSize, icon: CheckCircle2 },
        ].map((s) => (
          <Card key={s.label}>
            <CardContent className="p-4 flex items-center justify-between">
              <div>
                <p className="text-xs text-muted-foreground">{s.label}</p>
                <p className="text-xl font-bold">{s.value}</p>
              </div>
              <s.icon className="h-5 w-5 text-muted-foreground" />
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Languages */}
      {Object.keys(languages).length > 0 && (
        <Card>
          <CardHeader><CardTitle>Languages</CardTitle></CardHeader>
          <CardContent className="space-y-2">
            {Object.entries(languages).map(([lang, count]) => (
              <div key={lang} className="flex items-center justify-between py-1 border-b last:border-0 text-sm">
                <span className="font-medium capitalize">{lang}</span>
                <span className="text-muted-foreground">{count as number} file(s)</span>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      {/* File Browser */}
      <Card>
        <CardHeader><CardTitle>Files ({files.length})</CardTitle></CardHeader>
        <CardContent>
          {filesLoading ? (
            <Skeleton className="h-20 w-full" />
          ) : files.length > 0 ? (
            <div className="space-y-1 max-h-96 overflow-y-auto">
              {files.map((f: any) => (
                <div key={f.id || f.file_path} className="flex items-center justify-between px-2 py-1.5 rounded hover:bg-accent text-sm">
                  <div className="flex items-center gap-2">
                    <FileCode className="h-4 w-4 text-muted-foreground" />
                    <span>{f.file_path}</span>
                  </div>
                  <span className="text-xs text-muted-foreground">
                    {f.size_bytes ? `${Math.round(f.size_bytes / 1024)} KB` : ''}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {repo?.status === 'pending'
                ? 'Repository is empty. Upload a ZIP archive or connect GitHub to populate files.'
                : 'No files indexed in this repository yet.'}
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
