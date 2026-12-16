// A PHONE WITH ONE COMPUTER OPENS STRAIGHT INTO ITS CONVERSATION. THIS RUNS BEFORE THE REST OF THE FIRST SCREEN IS READ, SO
// NONE OF THAT IS WAITED FOR.

function straight() {
  const { computers = {}, used = [] } = JSON.parse(localStorage.getItem('happy.app') || '{}')
  const rooms = Object.keys(computers)
  const secret = new URLSearchParams(location.hash.slice(1)).get('s')

  // A CODE NOT USED YET IS FOR ADDING A COMPUTER, AND #home ASKS FOR THE LIST.
  if (rooms.length !== 1 || location.hash === '#home' || (secret && !used.includes(secret))) return false
  location.replace(`chat.html?c=${rooms[0]}`)
  return true
}

const leaving = straight()
