package com.agupta07505.smartisland.coucou.notas

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context

/** Sends what is left on disk when the network comes back, even with the app closed or after a reboot. */
class NotasReintentoService : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        if (NotasBus.estado.value.grabando) return false // the recording service is already uploading
        val q = NotasCola.get(this)
        q.clearStale()
        Thread {
            val ok = runCatching { q.drain() }.getOrDefault(false)
            NotasBus.update { it.copy(pendientes = q.pendingCount()) }
            jobFinished(params, !ok)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    companion object {
        private const val JOB = 5281

        fun programar(context: Context) {
            val job = JobInfo.Builder(JOB, ComponentName(context, NotasReintentoService::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setMinimumLatency(30_000)
                .setBackoffCriteria(60_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                .setPersisted(true)
                .build()
            runCatching { context.getSystemService(JobScheduler::class.java).schedule(job) }
        }
    }
}
