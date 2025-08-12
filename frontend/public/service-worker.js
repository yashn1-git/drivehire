self.addEventListener('push', function(event) {
  const data = event.data ? event.data.text() : 'DriveHire update'
  event.waitUntil(
    self.registration.showNotification('DriveHire', { body: data })
  )
})
