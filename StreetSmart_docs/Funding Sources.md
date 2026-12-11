| Source                        | Status      | Deadline |
| ----------------------------- | ----------- | -------- |
| CEAS                          | Applied     | -        |
| Cintrifuse Builder Fellows    | In Progress | ASAP     |
| Blue House Shinkle Fellowship | In Progress |          |
| YCombinator                   |             |          |
| Founder's League              |             |          |
| Speedrun A16Z                 |             |          |
| Leap Year                     |             |          |

## Application Answers
1. One-Line Description:
	Real-time infrastructure damage detection and reporting
2. What are you building?
	StreetSmart makes a windshield camera that turns city vehicles into road inspectors. Mounted on vehicles that already drive every street each week, it runs computer vision on board to catch potholes and road damage as they form, pin each one on a map, and blur faces and plates before anything leaves the vehicle. City crews get a live map of every street, with no one ever having to file a report.
3. What problem are you solving, and for whom?
	Today, cities maintain roads blind. Cincinnati alone has spent $8 million on potholes in the last five years, and it still only learns about one when a resident reports it on 311, which most never do, or when community responders drive every street for inspections. By then a cheap patch has become an expensive repair, or a wrecked car. Worse, it's uneven: streets in neighborhoods that don't call get fixed last.  
	We're building for the public works and data teams who decide what gets fixed first. Today they work off a complaint queue. We give them eyes on every street their sanitation fleet already drives, so they fix damage early, and every street gets the same attention.
4.  Do you have domain expertise in this area?
	I have research and work experience in training machine learning models. Sahil has work experience building embedded hardware devices. Raihan has work experience in back-end development.
5. How do you know people need what you're making?
	This project started in 2025 when the City of Cincinnati hosted a competition for proactively finding potholes. The Director of Performance and Data Analytics at City of Cincinnati reached out to us after the competition, and ever since then we've had multiple meetings with the officials at the city, receiving positive feedback and direction towards our product.
6. Tech Stack:
	Machine Learning: Yolo, SegFormer, YuNet, ConvNext  
	Hardware: OrangePi 5 Max + GPS positioning + FHD camera  
	On-device programming: Python  
	Backend: Go
7. Why did you pick this idea to work on?
	We didn't start with the idea. The city brought us the problem. In 2025 the City of Cincinnati ran a competition for ways to find potholes before residents report them, and we entered. Working on it, we saw that the expensive part of road inspection, driving every street, already happens every week: the sanitation fleet covers the whole city on its routes. What was missing was a cheap camera that can tell a pothole from a shadow or a manhole cover, and do it without sending faces and plates off the vehicle. That is a machine learning and embedded hardware problem, which is what the three of us do. After the competition, the city's Director of Performance and Data Analytics reached out, and every meeting since has given us a clearer picture of what the city needs.  
	We're also building this in our own city. Cincinnati has spent $8 million on potholes in five years and still learns about them from 311 calls, so the streets where nobody calls wait the longest. We want to fix that here first, then bring it to other cities that find potholes the same way.
8. Walk us through the last time you used AI to make something easier or better
	